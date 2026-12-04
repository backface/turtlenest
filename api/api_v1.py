## New SnapCloud API v1

import base64
import json
from bs4 import BeautifulSoup
from typing import List
from typing import Optional
from datetime import datetime
from django.utils import timezone
from django.conf import settings
from django.http import HttpResponse
from django.core.files.base import ContentFile
from django.contrib.auth import get_user_model
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.hashers import check_password
from django.core.exceptions import RequestDataTooBig, ValidationError
from django.core.validators import validate_email

from ninja import NinjaAPI
from ninja import Schema
from ninja.errors import HttpError
from allauth.account.adapter import get_adapter
from allauth.account.forms import ResetPasswordForm
from allauth.account.utils import filter_users_by_email, filter_users_by_username
from allauth.account.models import EmailAddress
# removed from allauth.account.utils import send_email_confirmation

from apps.projects.models import Project, Remix
from apps.projects.thumbnails import save_project_thumbnail
from apps.classrooms.models import Group, SelectedProject
from apps.users.verification import days_left, grace_days, mark_verified
from turtlenest.ratelimit import TOO_MANY, is_limited


api = NinjaAPI(
    title="TurtleNest / SnapCloud API",
    version="1.0.0",
    description="Implements current Snap! and SnapCloud API",
    urls_namespace="api-v1",
)


class RateLimited(Exception):
    pass


@api.exception_handler(RateLimited)
def rate_limited(request, exc):
    return api.create_response(request, {"errors": [TOO_MANY]}, status=429)


class NotFound(Exception):
    pass


@api.exception_handler(NotFound)
def not_found(request, exc):
    return api.create_response(request, {"errors": [str(exc)]}, status=404)


def get_project_or_404(username, projectname):
    try:
        return Project.objects.get(user__username=username, name=projectname)
    except Project.DoesNotExist:
        raise NotFound(f"Project {projectname} not found")


def get_visible_project_or_404(request, username, projectname):
    """Read endpoints: the owner, or anyone for public projects. Private and
    missing projects both 404 with the same body, so one cannot be
    distinguished from the other (#13)."""
    project = get_project_or_404(username, projectname)
    if not (
        request.user.is_authenticated and request.user.username == username
    ) and not project.is_public:
        raise NotFound(f"Project {projectname} not found")
    return project


def get_writable_project_or_404(request, username, projectname):
    """Mutating endpoints: the owner only. A non-owner gets the same 404 for
    private projects, 401 for public ones (#13)."""
    project = get_project_or_404(username, projectname)
    if not (request.user.is_authenticated and request.user.username == username):
        if not project.is_public:
            raise NotFound(f"Project {projectname} not found")
        raise HttpError(401, "Unauthorized. Note that this project is not public.")
    return project


@api.exception_handler(RequestDataTooBig)
def request_too_big(request, exc):
    limit = settings.DATA_UPLOAD_MAX_MEMORY_SIZE // (1024 * 1024)
    return api.create_response(
        request, {"errors": [f"Project is too big (max {limit} MB)"]}, status=413
    )


def check_rate_limit(request, group, username=None):
    if is_limited(request, group, username=username):
        raise RateLimited



###################################
# Schemas
###################################


class CurrentUser(Schema):
    username: str
    verified: bool = False
    id: int = 0
    # verified: bool = Field(None, alias="emailaddress_set.all.0.verified")

    @staticmethod
    def resolve_verified(obj):
        if obj.emailaddress_set.filter(primary=True).exists():
            return obj.emailaddress_set.filter(primary=True).first().verified
        else:
            return False


class ProjectBrief(Schema):
    id: int
    username: str
    projectname: str
    notes: str = None
    ispublic: bool = False
    ispublished: bool = False
    created: datetime
    lastshared: Optional[datetime]
    lastupdated: datetime
    created: datetime


class ProjectList(Schema):
    projects: List[ProjectBrief] = []


class Error(Schema):
    message: str


class Errors(Schema):
    errors: List[str] = []


class Message(Schema):
    message: str = ""


class LoginMessage(Schema):
    message: str = ""
    days_left: Optional[int] = None


class RedirectMessage(Schema):
    redirect: str = ""


class Info(Schema):
    title: str = ""
    redirect: str = ""
    message: str = ""


###################################
# Endpoints
###################################


@api.post("/init")
def init(request):
    """
    Returns an empty object for now
    """
    return {}


@api.get("/users/c", response={200: CurrentUser, 403: Error})
def current_user(request):
    """
    Get the current user
    """
    if request.user.is_authenticated:
        user = request.user
    else:
        user = CurrentUser(username="")
    return user


@api.post(
    "/users/{username}/login",
    response={200: LoginMessage, 400: Error},
    url_name="login",
    exclude_none=True,
)
def login_user(request, username: str, persist: bool = True):
    """
    Login a user
    """
    # unverified accounts may log in for UNVERIFIED_GRACE_DAYS after signup
    check_rate_limit(request, "api-login", username)
    password = request.body
    if isinstance(password, bytes):
        password = password.decode("utf-8")
    password = f"snap${password}"
    user = authenticate(request, username=username, password=password)
    if user is None:
        return Error(message="Wrong username or password")

    left = None
    if not user.is_email_verified():
        left = days_left(user)
        if left == 0:
            return api.create_response(
                request,
                {
                    "errors": [
                        f"Your account has not been verified within {grace_days()} days. "
                        "Please use the verification link that was sent to your email "
                        'address, or use "Resend Verification Email..." in the cloud menu.'
                    ]
                },
                status=403,
            )

    login(request, user)
    return LoginMessage(message=f"user {user.username} logged in.", days_left=left)


@api.post("/users/{username}", response={200: Info, 400: Errors}, url_name="signup")
def signup_user(
    request, username: str, email: str, password: str, password_repeat: str
):
    """
    Signup a user
    """
    check_rate_limit(request, "api-signup")
    User = get_user_model()
    password = f"snap${password}"
    password_repeat = f"snap${password_repeat}"

    if password != password_repeat:
        return 400, Errors(errors=["Passwords do not match"])

    email = email.strip().lower()
    try:
        validate_email(email)
    except ValidationError:
        return 400, Errors(errors=["Please enter a valid e-mail address"])

    # one error for both, so a probe cannot tell which one is taken (#13)
    if filter_users_by_email(email) or filter_users_by_username(username).exists():
        return 400, Errors(errors=["Username or e-mail address is already in use"])

    # shallow: the uniqueness check above already covered it
    try:
        username = get_adapter(request).clean_username(username, shallow=True)
    except ValidationError as e:
        return 400, Errors(errors=e.messages)

    # form = SignupForm(
    #     {
    #         "username": username,
    #         "email": email,
    #         "password1": password1,
    #         "password2": password2,
    #     })
    # if not form.is_valid():
    #     return 400, Errors(errors=form.errors)
    # form.save(request)
        
    user = User(username=username, email=email, password=password)
    user.set_password(password)
    user.save()

    # removed see https://codeberg.org/allauth/django-allauth/issues/4507#issuecomment-6046162
    # send_email_confirmation(request, user, user.email)
    EmailAddress.objects.add_email(request, user, user.email, confirm=True)

    return {
        "redirect": "/login",
        "title": "Account created",
        "message": (
            f"User {username} created. Verification email sent to {email}. "
            f"Please verify your account within {grace_days()} days."
        ),
    }


@api.get("/users/{username}/resendverification")
def resend_verification(request, username: str):
    """
    Resend verification email.
    """
    check_rate_limit(request, "api-resend-verification", username)
    User = get_user_model()
    try:
        user = User.objects.get(username=username)
    except User.DoesNotExist:
        # avoid leaking information about user existence
        # raise HttpError(404, "User not found.")
        return HttpResponse(status=200)

    if not user.is_email_verified():
        # removed see https://codeberg.org/allauth/django-allauth/issues/4507    
        # send_email_confirmation(request, user, user.email)
        email_address = user.emailaddress_set.first()
        email_address.send_confirmation()        
        pass
    else:
        # return Message(message = f"Email already verified.")
        return HttpResponse(status=200)
    return HttpResponse(status=200)


@api.post(
    "/users/{username}/password_reset",
    response=Message,
)
def request_password_change(request, username: str):
    """
    Request a password change.
    """
    check_rate_limit(request, "api-password-reset", username)
    User = get_user_model()
    # Unknown users get the same response as known ones (#13): the reset
    # link simply goes to no one.
    user = User.objects.filter(username=username).first()
    if user is not None:
        email = user.emailaddress_set.filter(primary=True).first()
        if email is not None:
            form = ResetPasswordForm(data={"email": email.email})
            if form.is_valid():
                form.save(request)
    return Message(message="password reset link is on the way")


@api.post("/users/{username}/newpassword")
def change_password(
    request, username: str, oldpassword: str, password_repeat: str, newpassword: str
):
    """
    Change a User's Password
    """
    check_rate_limit(request, "api-newpassword", username)
    User = get_user_model()
    errors = []

    if request.user.is_authenticated and request.user.username == username:
        user = User.objects.get(username=username)
        oldpassword = f"snap${oldpassword}"
        newpassword = f"snap${newpassword}"
        password_repeat = f"snap${password_repeat}"

        if newpassword != password_repeat:
            return api.create_response(
                request, {"errors": ["The provided passwords do not match"]}, status=400
            )

        if check_password(oldpassword, user.password):
            user.set_password(newpassword)
            user.save()
            user = authenticate(request, username=username, password=newpassword)
            login(request, user)
            return {
                "redirect": "/profile/",
                "title": "Password changed",
                "message": "Your password has been changed.",
            }
        else:
            errors.append("The provided password is wrong")
    else:
        raise HttpError(401, "Unauthorized. ")

    return api.create_response(request, {"errors": errors}, status=400)


@api.post("/logout", response=RedirectMessage, url_name="logout")
def logout_user(request):
    """
    Logout the current user
    """
    logout(request)
    return RedirectMessage(redirect="/")


@api.get("/projects/{username}", response=ProjectList, summary="Get a user's projects.")
def get_users_projects(request, username: str):
    """)
        # for project in 
    Get a user's projects.
    """
    if request.user.is_authenticated and request.user.username == username:
        projects = list(Project.objects.filter(user__username=username))
        # for project in projects:
        #     project.updated = str(project.date_updated).replace(" ", "T")

        return ProjectList(projects=projects)
    else:
        projects = Project.objects.filter(user__username=username, is_published=True)
        return ProjectList(projects=projects)


@api.get("/projects/{username}/{path:projectname}/versions")
def get_project_versions(request, username: str, projectname: str):
    """
    Get a Project's Versions (returns and empty array for now)
    """
    # project = Project.objects.get(user__username=username, name=projectname)
    return []


@api.post("/projects/{username}/{path:projectname}/metadata")
def set_project_visibility(
    request,
    username: str,
    projectname: str,
    ispublic: bool = None,
    ispublished: bool = None,
):
    """
    Change the project's visibility.
    """
    project = get_writable_project_or_404(request, username, projectname)
    if ispublished is not None:
        project.is_published = ispublished
        # publishing implies sharing
        if ispublished and not project.is_public:
            project.is_public = True
            project.last_shared = timezone.now()

        
    if ispublic is not None:
        project.is_public = ispublic
        if ispublic:
            project.last_shared = timezone.now()
        else:
            project.last_shared = None
            # non public so we also set published to false  
            project.is_published = False
        

    project.save()
    return Message(
        message=f"project {projectname} updated {ispublic}, {ispublished}"
    )


@api.get(
    "/projects/{username}/{path:projectname}/thumbnail",
    description="returns a base64 encoded image string",
)
def get_project_thumbnail(request, username: str, projectname: str):
    """
    Get a project's thumbnail.
    """
    project = get_visible_project_or_404(request, username, projectname)
    with open(f"{settings.MEDIA_ROOT}/{project.thumbnail}", "rb") as image_file:
        encoded_thumbnail = base64.b64encode(image_file.read()).decode("utf-8")
    return HttpResponse(
        f"data:image/png;base64,{encoded_thumbnail}", content_type="text/html"
    )


@api.delete("/projects/{username}/{path:projectname}")
def delete_project(request, username: str, projectname: str):
    """
    Delete a Project
    """
    project = get_writable_project_or_404(request, username, projectname)
    project.delete()
    return {
        "redirect": "",
        "message": f"project {projectname} has been deleted",
        "title": "Project deleted",
    }


@api.get(
    "/projects/{username}/{path:projectname}",
    description="returns XML project file",
)
def get_project(request, username: str, projectname: str, updatingnotes: bool = True):
    """
    Load a project.
    """
    project = get_visible_project_or_404(request, username, projectname)
    project.views = project.views + 1
    project.save(no_timestamp=True)
    with open(f"{settings.MEDIA_ROOT}/{project.project_file}", "r") as project_file:
        contents = project_file.read()
    return HttpResponse(
        f'<snapdata>{contents}<media name="{project.name}" app="Snap! 4.2, http://snap.berkeley.edu" version="1"/></snapdata>',
        content_type="text/xml",
    )


@api.post(
    "/projects/{username}/{path:projectname}",
    description="saves a project",
)
def save_project(request, username: str, projectname: str):
    """
    Save a Project
    """
    # are we the same user who requested to save the project?
    if not (request.user.is_authenticated and request.user.username == username):
        raise HttpError(403, "Not Allowed.")

    # print(type(request.body))
    data = json.loads(request.body.decode("utf-8"))
    # return {}
    # string = f"{request.body}"
    # print(json.loads(string))
    # print(json.loads(str(request.body, encoding="utf-8")))
    # print("------------------------------")

    contents = data["xml"]

    # print(contents)
    notes = data["notes"]
    thumbnail = data["thumbnail"]
    soup = BeautifulSoup(contents, "xml")

    # # we look for the first instances (less elegant but it might be nested)
    # thumbnail = soup.find_all("thumbnail")[0].text if soup.find_all("thumbnail") else thumbnail
    thumbnail = soup.find_all("pentrails")[0].text if soup.find_all("pentrails") else thumbnail

          
    # notes = soup.find_all("notes")[0].text if soup.find_all("notes") else None
    # # tag = soup.find_all("tags")[0].text if soup.find_all("notes") else None

    project, created = Project.objects.get_or_create(
        user=request.user, name=projectname
    )
    # new projects are published, existing ones keep their visibility
    if created:
        project.is_public = True
        project.is_published = True
    project.notes = notes
    project.update_tags_from_notes()
    project.update_embeddings()
    project.date_updated = timezone.now()
    project.save()

    # save project file
    project.project_file.save(project.slug + ".xml", ContentFile(contents))

    # validated, re-encoded as PNG; an invalid thumbnail is logged and skipped
    save_project_thumbnail(project, thumbnail)
    # saving a project counts as verification
    mark_verified(request.user)
    project.save()

    # are we logged into a group? add a reference there as well
    try:
        if "group" in request.session:
            if request.session["group"]:
                group = Group.objects.get(id=request.session["group"])
                if group.current_unit:
                    SelectedProject.objects.get_or_create(
                        group=group,
                        project=project,
                        is_starter=False,
                        unit_id=group.current_unit,
                    )
                else:
                    SelectedProject.objects.get_or_create(
                        group=group,
                        project=project,
                        is_starter=False
                    )
    except Group.DoesNotExist:
        del request.session["group"]
        pass

    # Are we a remix? then add remix
    orig_creator = soup.find_all("origCreator")[0].text if soup.find_all("origCreator") else None
    orig_name = soup.find_all("origName")[0].text if soup.find_all("origName") else None
    if orig_creator != username or orig_name != projectname:
        try:        
            remixed_from = Project.objects.get(user__username=orig_creator, name=orig_name)
            new_remix, created = Remix.objects.get_or_create(
                original_project=remixed_from,
                remixed_project=project,
            )
            new_remix.save()
        except Project.DoesNotExist:
            pass #ingore projects that don't exit
        
    return Message(message=f"project {projectname} saved")

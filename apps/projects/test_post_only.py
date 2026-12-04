from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse

from apps.classrooms.models import Group, Unit
from .models import Image, Project

User = get_user_model()


class PostOnlyTests(TestCase):
    """Views that change something reject GET and need a CSRF token."""

    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username="owner", password="pw")
        cls.project = Project.objects.create(name="p", user=cls.user)
        cls.image = Image.objects.create(project=cls.project, file="x.png")
        cls.group = Group.objects.create(title="Class", host=cls.user)
        cls.group.members.add(cls.user)
        cls.unit = Unit.objects.create(group=cls.group, title="Unit", number=1)

    def urls(self):
        for name in ("delete", "like", "share", "unshare", "publish", "unpublish"):
            yield reverse(f"projects:{name}", args=[self.project.id])
        for name in ("delete_media", "feature_media", "unfeature_media"):
            yield reverse(f"projects:{name}", args=[self.image.id])
        for name in ("unit_delete", "unit_activate", "unit_deactivate"):
            yield reverse(f"groups:{name}", args=[self.unit.id])
        yield reverse("groups:leave")
        yield reverse("groups:addstarter", args=[self.group.id, self.project.id])
        yield reverse("groups:remove_member", args=[self.group.id, "owner"])
        yield reverse("groups:remove_project", args=[self.group.id, 1])

    def test_get_is_rejected(self):
        self.client.force_login(self.user)
        for url in self.urls():
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 405)

    def test_post_without_csrf_token_is_rejected(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.user)
        for url in self.urls():
            with self.subTest(url=url):
                self.assertEqual(client.post(url).status_code, 403)

    def test_buttons_post(self):
        self.client.force_login(self.user)
        pages = {
            reverse("projects:detail_by_id", args=[self.project.id]): [
                reverse("projects:delete", args=[self.project.id]),
            ],
            reverse("projects:edit", args=[self.project.id]): [
                reverse("projects:delete_media", args=[self.image.id]),
                reverse("projects:feature_media", args=[self.image.id]),
            ],
            reverse("groups:group_detail", args=[self.group.id]): [
                reverse("groups:leave"),
                reverse("groups:unit_activate", args=[self.unit.id]),
                reverse("groups:unit_delete", args=[self.unit.id]),
            ],
        }
        for page, actions in pages.items():
            response = self.client.get(page, follow=True)
            for action in actions:
                with self.subTest(action=action):
                    self.assertContains(response, f'method="post" action="{action}"')

    def test_post_works(self):
        self.client.force_login(self.user)
        self.client.post(reverse("projects:feature_media", args=[self.image.id]))
        self.project.refresh_from_db()
        self.assertEqual(self.project.image_is_featured, self.image.id)
        self.client.post(reverse("groups:unit_delete", args=[self.unit.id]))
        self.assertFalse(Unit.objects.exists())
        self.client.post(reverse("projects:delete", args=[self.project.id]))
        self.assertFalse(Project.objects.filter(pk=self.project.id).exists())

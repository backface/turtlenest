import base64
import json
import os
from io import BytesIO

from PIL import Image
from django.conf import settings
from django.core import mail
from django.test import TestCase
from django.contrib.auth import get_user_model
from apps.projects.models import Project
from allauth.account.models import EmailAddress


User = get_user_model()

class APITestCase(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='testuser', email='test@example.com', password='snap$testpass')
        self.user_email = EmailAddress.objects.create(user=self.user, email='test@example.com', primary=True, verified=True)
        self.user2 = User.objects.create_user(username='testuse2r', email='test@example.com', password='snap$testpass')
        self.project = Project.objects.create(user=self.user, name='testproject', is_public=True)

    def test_init(self):
        response = self.client.post('/api/v1/init')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {})

    def test_current_user(self):
        self.client.login(username='testuser', password='snap$testpass')
        response = self.client.get('/api/v1/users/c')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['username'], 'testuser')

    def test_login_user(self):
        response = self.client.post('/api/v1/users/testuser/login', data='testpass', content_type='text/plain')
        self.assertEqual(response.status_code, 200)
        self.assertIn('logged in', response.json()['message'])

    def test_signup_user(self):
        response = self.client.post('/api/v1/users/newuser?email=newuser@example.com&password=newpass&password_repeat=newpass', 
            content_type='application/json')
        self.assertEqual(response.status_code, 200)
        self.assertIn('Account created', response.json()['title'])

        response = self.client.post('/api/v1/users/newuser/login', data='newpass', content_type='text/plain')
        self.assertEqual(response.status_code, 200)
        self.assertIn('logged in', response.json()['message'])


    def test_signup_errors_do_not_reveal_what_is_taken(self):
        """A taken username and a taken e-mail give the same error."""
        # username taken (testuse2r exists), e-mail free
        response = self.client.post(
            '/api/v1/users/testuse2r?email=new@example.com&password=pass123&password_repeat=pass123',
            content_type='application/json')
        self.assertEqual(response.status_code, 400)
        expected = response.json()

        # e-mail taken (test@example.com belongs to testuser), username free
        response = self.client.post(
            '/api/v1/users/newuser?email=test@example.com&password=pass123&password_repeat=pass123',
            content_type='application/json')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json(), expected)

        # neither attempt created a user
        self.assertFalse(User.objects.filter(username='newuser').exists())
        self.assertEqual(User.objects.get(username='testuse2r').email, 'test@example.com')

    def test_resend_verification(self):
        url = '/api/v1/users/{}/resendverification'
        # the client sends POST and needs a non-empty body
        response = self.client.post(url.format('testuser'), content_type='application/json')
        self.assertEqual(response.status_code, 200)
        self.assertIn('verification email', response.json()['message'])
        self.assertEqual(self.client.get(url.format('testuser')).json(), response.json())
        self.assertEqual(self.client.post(url.format('ghostuser')).json(), response.json())

    def test_resend_verification_sends_mail_to_unverified_user(self):
        user = User.objects.create_user(username='unverified', email='unverified@example.com')
        user.emailaddress_set.create(email=user.email, primary=True, verified=False)
        self.client.post('/api/v1/users/unverified/resendverification')
        self.assertEqual([m.to for m in mail.outbox], [['unverified@example.com']])

    def test_request_password_change(self):
        response = self.client.post('/api/v1/users/testuser/password_reset')
        self.assertEqual(response.status_code, 200)
        self.assertIn('password reset link', response.json()['message'])

    def test_password_reset_is_indistinguishable_for_unknown_users(self):
        """Known and unknown users get the same password reset response."""
        known = self.client.post('/api/v1/users/testuser/password_reset')
        self.assertEqual(known.status_code, 200)
        self.assertEqual(known.json(), {'message': 'password reset link is on the way'})
        known_mail_count = len(mail.outbox)
        self.assertGreater(known_mail_count, 0)  # the known user got the reset mail

        unknown = self.client.post('/api/v1/users/ghostuser/password_reset')
        self.assertEqual(unknown.status_code, known.status_code)
        self.assertEqual(unknown.json(), known.json())
        self.assertEqual(len(mail.outbox), known_mail_count)  # nothing was sent

    def test_change_password(self):
        self.client.login(username='testuser', password='snap$testpass')
        response = self.client.post('/api/v1/users/testuser/newpassword?oldpassword=testpass&newpassword=newpass&password_repeat=newpass', content_type='application/json')
        self.assertEqual(response.status_code, 200)
        self.assertIn('Password changed', response.json()['title'])

    def test_logout_user(self):
        self.client.login(username='testuser', password='snap$testpass')
        response = self.client.post('/api/v1/logout')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['redirect'], '/')

    def test_save_load_delete_project(self):
        self.client.login(username='testuser', password='snap$testpass')
        data = {
            'xml': '<project name="testfile" app="Snap! 9.0, https://snap.berkeley.edu" version="2"><notes>a test note</notes><thumbnail>data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAKAAAAB4CAYAAAB1ovlvAAACqElEQVR4Xu3XMY7aUABF0e99QA/LAYkN0bAgEKuBjUBBRqSYYmaSKIWvZB3Xlp58/xHG0+vjGi4FogITgFF5s+8CAIKQFgAwzW8cQAbSAgCm+Y0DyEBaAMA0v3EAGUgLAJjmNw4gA2kBANP8xgFkIC0AYJrfOIAMpAUATPMbB5CBtACAaX7jADKQFgAwzW8cQAbSAgCm+Y0DyEBaAMA0v3EAGUgLAJjmNw4gA2kBANP8xgFkIC0AYJrfOIAMpAUATPMbB5CBtACAaX7jADKQFgAwzW8cQAbSAgCm+Y0DyEBaAMA0v3EAGUgLAJjmNw4gA2kBANP8xgFkIC0…7"></list></sounds><variables></variables><blocks></blocks><scripts></scripts><sprites select="1"><sprite name="Sprite" idx="1" x="0" y="0" heading="90" scale="1" volume="100" pan="0" rotation="1" draggable="true" costume="0" color="80,80,80,1" pen="tip" id="12"><costumes><list struct="atomic" id="13"></list></costumes><sounds><list struct="atomic" id="14"></list></sounds><blocks></blocks><variables></variables><scripts></scripts></sprite></sprites></stage><variables></variables></scene></scenes></project>',
            'notes': 'a test notes',
            'thumbnail': 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAKAAAAB4CAYAAAB1ovlvAAACqElEQVR4Xu3XMY7aUABF0e99QA/LAYkN0bAgEKuBjUBBRqSYYmaSKIWvZB3Xlp58/xHG0+vjGi4FogITgFF5s+8CAIKQFgAwzW8cQAbSAgCm+Y0DyEBaAMA0v3EAGUgLAJjmNw4gA2kBANP8xgFkIC0AYJrfOIAMpAUATPMbB5CBtACAaX7jADKQFgAwzW8cQAbSAgCm+Y0DyEBaAMA0v3EAGUgLAJjmNw4gA2kBANP8xgFkIC0AYJrfOIAMpAUATPMbB5CBtACAaX7jADKQFgAwzW8cQAbSAgCm+Y0DyEBaAMA0v3EAGUgLAJjmNw4gA2kBANP8xgFkIC0AYJrfOIAMpAUATPMbB5CBtACAaX7jADKQFgAwzW8cQAbSAgCm+Y0DyEBaAMA0v3EAGUgLAPhD/u12O47H4zgcDukBLX0cwD+c8H6/H6/X633H7XYb1+t1rNfrpZuY9fkA/Evu3W735Y5pmsbz+Rzn83nWw1riGID/CfDxeIzL5bJEE7M+E4D/+Aq+3+/vV/BqtZr1gJY+BuAPJ7zZbMbpdBrfvYKXjmLO5wNwztq2vv6f/vjK+/2Z51IgKOAXMIhu8rMAgDSkBQBM8xsHkIG0AIBpfuMAMpAWADDNbxxABtICAKb5jQPIQFoAwDS/cQAZSAsAmOY3DiADaQEA0/zGAWQgLQBgmt84gAykBQBM8xsHkIG0AIBpfuMAMpAWADDNbxxABtICAKb5jQPIQFoAwDS/cQAZSAsAmOY3DiADaQEA0/zGAWQgLQBgmt84gAykBQBM8xsHkIG0AIBpfuMAMpAWADDNbxxABtICAKb5jQPIQFoAwDS/cQAZSAsAmOY3DiADaQEA0/zGAWQgLQBgmt84gAykBQBM8xsHkIG0AIBpfuMAMpAWADDNb/wXK14Ct+2fpIIAAAAASUVORK5CYII='
        }
        response = self.client.post('/api/v1/projects/testuser/newproject', data=json.dumps(data), content_type='application/json')
        self.assertEqual(response.status_code, 200)
        self.assertIn('project newproject saved', response.json()['message'])

        response = self.client.get('/api/v1/projects/testuser')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()['projects']), 2)

        response = self.client.get('/api/v1/projects/testuser/newproject/thumbnail')
        self.assertEqual(response.status_code, 200)
        self.assertIn('data:image/png;base64,', response.content.decode())

        response = self.client.delete('/api/v1/projects/testuser/newproject')
        self.assertEqual(response.status_code, 200)
        self.assertIn('project newproject has been deleted', response.json()['message'])        

    def _html_thumbnails_in_media(self):
        """*.html files under the media thumbs tree (what the attack writes)."""
        found = []
        thumbs_root = os.path.join(settings.MEDIA_ROOT, 'projects', 'thumbs')
        if os.path.isdir(thumbs_root):
            for root, _, files in os.walk(thumbs_root):
                found.extend(f for f in files if f.lower().endswith('.html'))
        return found

    def test_save_project_drops_html_thumbnail(self):
        self.client.login(username='testuser', password='snap$testpass')
        payload = base64.b64encode(b'<script>alert(1)</script>').decode()
        data = {
            'xml': '<project name="evil" app="Snap! 9.0, https://snap.berkeley.edu" version="2"><notes>n</notes></project>',
            'notes': 'n',
            'thumbnail': f'data:text/html;base64,{payload}',
        }
        response = self.client.post('/api/v1/projects/testuser/evil', data=json.dumps(data), content_type='application/json')
        # the project is saved, the invalid thumbnail is dropped
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Project.objects.get(user__username='testuser', name='evil').thumbnail)
        self.assertEqual(self._html_thumbnails_in_media(), [])

    def test_save_project_drops_non_image_bytes_with_image_mime(self):
        self.client.login(username='testuser', password='snap$testpass')
        payload = base64.b64encode(b'<html><body><img src=x onerror=alert(1)></body></html>').decode()
        data = {
            'xml': '<project name="evil2" app="Snap! 9.0, https://snap.berkeley.edu" version="2"><notes>n</notes></project>',
            'notes': 'n',
            'thumbnail': f'data:image/png;base64,{payload}',
        }
        response = self.client.post('/api/v1/projects/testuser/evil2', data=json.dumps(data), content_type='application/json')
        # the project is saved, the invalid thumbnail is dropped
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Project.objects.get(user__username='testuser', name='evil2').thumbnail)
        self.assertEqual(self._html_thumbnails_in_media(), [])

    def test_save_project_drops_oversized_image(self):
        self.client.login(username='testuser', password='snap$testpass')
        buf = BytesIO()
        Image.new('RGB', (5000, 5000), 'red').save(buf, format='PNG')
        payload = base64.b64encode(buf.getvalue()).decode()
        data = {
            'xml': '<project name="evil3" app="Snap! 9.0, https://snap.berkeley.edu" version="2"><notes>n</notes></project>',
            'notes': 'n',
            'thumbnail': f'data:image/png;base64,{payload}',
        }
        response = self.client.post('/api/v1/projects/testuser/evil3', data=json.dumps(data), content_type='application/json')
        # the project is saved, the invalid thumbnail is dropped
        self.assertEqual(response.status_code, 200)
        self.assertFalse(Project.objects.get(user__username='testuser', name='evil3').thumbnail)
        self.assertEqual(self._html_thumbnails_in_media(), [])

    def test_get_users_projects(self):
        self.client.login(username='testuser', password='snap$testpass')
        response = self.client.get('/api/v1/projects/testuser')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()['projects']), 1)

    # def test_get_project_thumbnail(self):
    #     response = self.client.get('/api/v1/projects/testuser/newproject/thumbnail')
    #     self.assertEqual(response.status_code, 200)
    #     self.assertIn('data:image/png;base64,', response.content.decode())

    # def test_get_project(self):
    #     response = self.client.get('/api/v1/projects/testuser/newproject')
    #     self.assertEqual(response.status_code, 200)
    #     self.assertIn('<snapdata>', response.content.decode())

    def test_get_project_versions(self):
        response = self.client.get('/api/v1/projects/testuser/testproject/versions')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), [])

    def test_set_project_visibility(self):
        self.client.login(username='testuser', password='snap$testpass')
        response = self.client.post('/api/v1/projects/testuser/testproject/metadata?ispublic=false&ispublished=false')
        self.assertEqual(response.status_code, 200)
        self.assertIn('project testproject updated', response.json()['message'])

        response = self.client.post('/api/v1/logout')
        self.assertEqual(response.status_code, 200)

        self.client.login(username='testuser2', password='snap$testpass')
        response = self.client.get('/api/v1/projects/testuser')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()['projects']), 0)        

    def test_private_project_is_indistinguishable_from_missing(self):
        """A private project and a missing one return the same 404."""
        Project.objects.create(user=self.user, name='secret', is_public=False)

        response = self.client.get('/api/v1/projects/ghost/secret')
        self.assertEqual(response.status_code, 404)
        expected = response.json()

        endpoints = [
            (self.client.get, '/api/v1/projects/testuser/secret'),
            (self.client.get, '/api/v1/projects/testuser/secret/thumbnail'),
            (self.client.post, '/api/v1/projects/testuser/secret/metadata?ispublic=true'),
            (self.client.delete, '/api/v1/projects/testuser/secret'),
        ]
        self.client.logout()
        for phase in ['unauthenticated', 'other user']:
            if phase == 'other user':
                self.client.login(username='testuse2r', password='snap$testpass')
            for method, path in endpoints:
                with self.subTest(phase=phase, path=path):
                    response = method(path)
                    self.assertEqual(response.status_code, 404)
                    self.assertEqual(response.json(), expected)

        # nothing was changed: the project still exists and is still private
        project = Project.objects.get(user__username='testuser', name='secret')
        self.assertFalse(project.is_public)

        # the owner can still read and modify their own private project
        self.client.login(username='testuser', password='snap$testpass')
        data = {
            'xml': '<project name="secret" app="Snap! 9.0, https://snap.berkeley.edu" version="2"><notes>n</notes></project>',
            'notes': 'n',
            'thumbnail': 'data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNkYPhfDwAChwGA60e6kgAAAABJRU5ErkJggg==',
        }
        response = self.client.post('/api/v1/projects/testuser/secret', data=json.dumps(data), content_type='application/json')
        self.assertEqual(response.status_code, 200)
        project = Project.objects.get(user__username='testuser', name='secret')
        self.assertFalse(project.is_public)
        self.assertEqual(self.client.get('/api/v1/projects/testuser/secret').status_code, 200)
        self.assertEqual(self.client.get('/api/v1/projects/testuser/secret/thumbnail').status_code, 200)

    def test_delete_project(self):
        self.client.login(username='testuser', password='snap$testpass')
        response = self.client.delete('/api/v1/projects/testuser/testproject')
        self.assertEqual(response.status_code, 200)
        self.assertIn('project testproject has been deleted', response.json()['message'])


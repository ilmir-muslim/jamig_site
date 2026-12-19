from datetime import date

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse

from .models import NewspaperBlock, NewspaperIssue, validate_image_format

User = get_user_model()


class NewspaperPublicTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.issue = NewspaperIssue.objects.create(
            title="Тестовый выпуск",
            number="1 (100)",
            issue_date=date(2026, 1, 1),
            status="published",
        )
        cls.article = NewspaperBlock.objects.create(
            issue=cls.issue,
            title="Статья номера",
            block_type="article",
            content="Первый абзац статьи.",
            is_front_page=True,
        )
        cls.paid_ad = NewspaperBlock.objects.create(
            issue=cls.issue,
            title="Оплаченное объявление",
            block_type="ad",
            ad_paid=True,
        )
        cls.unpaid_ad = NewspaperBlock.objects.create(
            issue=cls.issue,
            title="Неоплаченное объявление",
            block_type="ad",
            ad_paid=False,
        )

    def test_issue_list_renders(self):
        response = self.client.get(reverse("newspaper_home"))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.issue.title)

    def test_issue_detail_renders_and_counts_views(self):
        url = reverse("newspaper_issue_detail", kwargs={"slug": self.issue.slug})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.issue.refresh_from_db()
        self.assertEqual(self.issue.views_count, 1)

    def test_unpaid_ad_hidden_on_public_page(self):
        url = reverse("newspaper_issue_detail", kwargs={"slug": self.issue.slug})
        response = self.client.get(url)
        self.assertContains(response, self.paid_ad.title)
        self.assertNotContains(response, self.unpaid_ad.title)

    def test_draft_issue_not_public(self):
        self.issue.status = "draft"
        self.issue.save()
        url = reverse("newspaper_issue_detail", kwargs={"slug": self.issue.slug})
        self.assertEqual(self.client.get(url).status_code, 404)


class NewspaperEditorTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.editor = User.objects.create_user(
            email="editor@example.com",
            password="pass12345",
            user_type="newspaper_editor",
        )
        cls.issue = NewspaperIssue.objects.create(
            title="Выпуск редактора",
            number="2 (101)",
            issue_date=date(2026, 2, 1),
            editor=cls.editor,
        )
        cls.block = NewspaperBlock.objects.create(
            issue=cls.issue, title="Материал", content="Текст материала."
        )

    def setUp(self):
        self.client.force_login(self.editor)

    def test_editor_dashboard_renders(self):
        response = self.client.get(reverse("newspaper_editor_dashboard"))
        self.assertEqual(response.status_code, 200)

    def test_issue_edit_renders(self):
        response = self.client.get(
            reverse("newspaper_editor_issue_edit", kwargs={"pk": self.issue.pk})
        )
        self.assertEqual(response.status_code, 200)

    def test_block_edit_get_renders(self):
        response = self.client.get(
            reverse("newspaper_editor_block_edit", kwargs={"pk": self.block.pk})
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, self.block.title)

    def test_editor_settings_renders(self):
        response = self.client.get(reverse("newspaper_editor_settings"))
        self.assertEqual(response.status_code, 200)

    def test_other_editor_cannot_access_issue(self):
        other = User.objects.create_user(
            email="other@example.com",
            password="pass12345",
            user_type="newspaper_editor",
        )
        self.client.force_login(other)
        response = self.client.get(
            reverse("newspaper_editor_issue_edit", kwargs={"pk": self.issue.pk})
        )
        self.assertEqual(response.status_code, 404)


class ValidateImageFormatTests(TestCase):
    def test_rejects_non_image(self):
        fake = SimpleUploadedFile("evil.jpg", b"not an image", content_type="image/jpeg")
        with self.assertRaises(ValidationError):
            validate_image_format(fake)

    def test_accepts_valid_image(self):
        import io

        from PIL import Image

        buf = io.BytesIO()
        Image.new("RGB", (10, 10), "red").save(buf, format="PNG")
        uploaded = SimpleUploadedFile("ok.png", buf.getvalue(), content_type="image/png")
        validate_image_format(uploaded)
        self.assertEqual(uploaded.tell(), 0)

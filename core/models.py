from django.db import models
from django.contrib.auth.models import User
import os
import uuid
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.utils import timezone
from django.contrib.contenttypes.fields import GenericForeignKey, GenericRelation
from django.contrib.contenttypes.models import ContentType
import datetime
from django.conf import settings
from django.core.validators import MaxValueValidator, MinValueValidator
import re
from django.db.models.signals import post_save, post_delete
from django.dispatch import receiver
from .validators import validate_image_file




class PDFExportJob(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    requested_by = models.ForeignKey(User, on_delete=models.CASCADE, related_name='pdf_exports')
    target_user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='+')
    answer_ids = models.JSONField(default=list)
    root_question_id = models.PositiveIntegerField(null=True, blank=True)
    status = models.CharField(max_length=12, default='queued', db_index=True,
                             choices=[('queued', 'Sırada'), ('running', 'Hazırlanıyor'),
                                      ('ready', 'Hazır'), ('failed', 'Başarısız')])
    stage = models.CharField(max_length=12, default='queued')
    error = models.CharField(max_length=500, blank=True)
    filename = models.CharField(max_length=255)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField(db_index=True)

    class Meta:
        ordering = ['created_at']


class Invitation(models.Model):
    code = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    sender = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name='sent_invitations', null=True, blank=True
    )
    quota_granted = models.PositiveIntegerField(default=0)  # Eklendi
    is_used = models.BooleanField(default=False)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    used_by = models.ForeignKey(
        User, on_delete=models.SET_NULL, related_name='used_invitations', null=True, blank=True
    )

    def __str__(self):
        return f"Invitation from {self.sender.username if self.sender else 'System'}"


class InvitationTransfer(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    sender = models.ForeignKey(User, on_delete=models.CASCADE, related_name='invitation_transfers_sent')
    recipient = models.ForeignKey(User, on_delete=models.CASCADE, related_name='invitation_transfers_received')
    amount = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at', '-id']
        constraints = [
            models.CheckConstraint(check=models.Q(amount__gte=1), name='invitation_transfer_positive'),
            models.CheckConstraint(check=~models.Q(sender=models.F('recipient')), name='invitation_transfer_other_user'),
        ]

class UserProfile(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    invitation_quota = models.PositiveIntegerField(default=0)
    following = models.ManyToManyField('self', symmetrical=False, related_name='followers', blank=True)
    photo = models.ImageField(upload_to='profile_photos/', blank=True, null=True, validators=[validate_image_file])

    # Last active timestamp (updated by middleware while user is browsing)
    last_seen = models.DateTimeField(null=True, blank=True)
    online_chat_last_read_at = models.DateTimeField(null=True, blank=True)

    # Keep the existing column so deployed permissions survive feature retirement.
    can_manage_attendance = models.BooleanField(
        default=False, db_column='is_dj', verbose_name='Devam Cetveli Yetkisi',
    )
    can_upload_files = models.BooleanField(default=False, verbose_name='Dosya Yukleme Yetkisi')

    # Renk ayarları alanları
    background_color = models.CharField(max_length=7, default='#F5F0E6') #genel arka plan
    text_color = models.CharField(max_length=7, default='#1F1A14')
    message_bubble_color = models.CharField(max_length=7, default='#DCE8DE')
    tbas_color=models.CharField(max_length=7, default='#1F1A14')

    yanit_card = models.CharField(max_length=7, default='#FFF9F0')
    header_background_color = models.CharField(max_length=7, default='#22312B')
    header_text_color = models.CharField(max_length=7, default='#F7F2E8')
    link_color = models.CharField(max_length=7, default='#2F6B4F')
    link_hover_color = models.CharField(max_length=7, default='#1E4D38')

    button_background_color = models.CharField(max_length=7, default='#B08D57')
    button_hover_background_color = models.CharField(max_length=7, default='#9A7747')
    button_text_color = models.CharField(max_length=7, default='#FAF7F0')

    secondary_button_background_color = models.CharField(max_length=7, default='#2E3A2F')
    secondary_button_hover_background_color = models.CharField(max_length=7, default='#243028')
    secondary_button_text_color = models.CharField(max_length=7, default='#F7F2E8')

    font_size = models.IntegerField(default=18)

    hover_background_color = models.CharField(max_length=7, default='#E7DFD2')
    icon_color = models.CharField(max_length=7, default='#22312B')
    icon_hover_color = models.CharField(max_length=7, default='#B08D57')
    answer_background_color = models.CharField(max_length=7, default='#F5F0E6')
    content_background_color = models.CharField(max_length=7, default='#FFF9F0')
    tab_background_color = models.CharField(max_length=7, default='#EFE6D8')
    tab_text_color = models.CharField(max_length=7, default='#1F1A14')
    tab_active_background_color = models.CharField(max_length=7, default='#FFF9F0')
    tab_active_text_color = models.CharField(max_length=7, default='#22312B')
    dropdown_text_color = models.CharField(max_length=7, default='#1F1A14')
    dropdown_hover_background_color = models.CharField(max_length=7, default='#E7DFD2')
    dropdown_hover_text_color = models.CharField(max_length=7, default='#22312B')
    nav_link_hover_color = models.CharField(max_length=7, default='#FAF7F0')

    nav_link_hover_bg = models.CharField(max_length=7, default='#2B3D35')

    pagination_background_color = models.CharField(max_length=7, default='#FFF9F0')
    pagination_text_color = models.CharField(max_length=7, default='#22312B')
    # pagination_active_background_color = models.CharField(max_length=7, default='#007bff')
    # pagination_active_text_color = models.CharField(max_length=7, default='#ffffff')

    font_family = models.CharField(max_length=100, default='Crimson+Text')

    # Kelime çıkarma için alan (virgülle ayrılmış)
    excluded_words = models.TextField(blank=True, default='', help_text='Virgülle ayrılmış çıkarılacak kelimeler')

    # Diğer renk alanlarını da ekleyin

    def __str__(self):
        return f"{self.user.username}'s profile"


class DailyVisitor(models.Model):
    """
    Read-only history of the former IP and user agent based daily estimates.
    """

    date = models.DateField(db_index=True)
    visitor_hash = models.CharField(max_length=64)
    first_seen_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("date", "visitor_hash")
        ordering = ["-date", "-last_seen_at"]
        indexes = [
            models.Index(fields=["date", "visitor_hash"]),
        ]

    def __str__(self):
        return f"{self.date} - {self.visitor_hash[:10]}"


class VisitSession(models.Model):
    """
    New visitor_hash values use v2: and a digest of a signed random browser ID.

    A visit is restarted after a period of inactivity in middleware, so this
    model approximates "visits/sessions" rather than unique devices.
    """

    date = models.DateField(db_index=True)
    visit_token = models.UUIDField(default=uuid.uuid4, unique=True, editable=False)
    visitor_hash = models.CharField(max_length=64, blank=True, default="")
    user = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="visit_sessions",
    )
    started_at = models.DateTimeField(auto_now_add=True)
    last_seen_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-started_at"]
        indexes = [
            models.Index(fields=["date", "started_at"]),
            models.Index(fields=["date", "visitor_hash"]),
        ]

    def __str__(self):
        return f"{self.date} - {self.visit_token}"


class AttendanceSheetConfig(models.Model):
    """
    Stores the editable personnel layout for the printable attendance sheet.
    """

    key = models.CharField(max_length=32, unique=True, default="default")
    sheets = models.JSONField(default=list)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="updated_attendance_sheet_configs",
    )

    class Meta:
        ordering = ["key"]

    def __str__(self):
        return f"Attendance sheet config: {self.key}"


class AttendanceDayState(models.Model):
    """
    Stores daily I/G/R marks separately from the reusable personnel layout.
    """

    date = models.DateField(unique=True)
    marks = models.JSONField(default=dict)
    updated_at = models.DateTimeField(auto_now=True)
    updated_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="updated_attendance_day_states",
    )

    class Meta:
        ordering = ["-date"]
        indexes = [
            models.Index(fields=["date"]),
        ]

    def __str__(self):
        return f"Attendance marks: {self.date}"


class SiteWordSnapshot(models.Model):
    """One shared aggregate. Never cache rendered pages, profiles or filter inputs."""
    generation = models.UUIDField(default=uuid.uuid4, editable=False)
    summary = models.JSONField(default=dict)
    vocabulary = models.BinaryField(default=bytes)
    question_cursor = models.BigIntegerField(default=0)
    answer_cursor = models.BigIntegerField(default=0)

    @classmethod
    def invalidate(cls, using, *, added=None):
        rows = cls.objects.using(using).filter(pk=1)
        generation = uuid.uuid4()
        if added is not None:
            # A late commit with a lower ID must force a rebuild, otherwise a
            # cursor-based scan could permanently skip it.
            cursor = added._meta.model_name + '_cursor'
            if rows.filter(**{cursor + '__lt': added.pk}).update(generation=generation):
                return
        rows.update(generation=generation, summary={}, vocabulary=b'',
                    question_cursor=0, answer_cursor=0)


class ContentQuerySet(models.QuerySet):
    """Django bulk writes bypass the post_save signal."""
    def update(self, **kwargs):
        changed = super().update(**kwargs)
        if changed and ('answer_text' in kwargs or 'question_text' in kwargs):
            SiteWordSnapshot.invalidate(self.db)
        return changed

    def bulk_create(self, *args, **kwargs):
        rows = super().bulk_create(*args, **kwargs)
        if rows:
            SiteWordSnapshot.invalidate(self.db)
        return rows


class Question(models.Model):
    objects = ContentQuerySet.as_manager()
    question_text = models.CharField(max_length=255)
    slug = models.SlugField(max_length=255, unique=True, blank=True)  # SEO-friendly URL
    subquestions = models.ManyToManyField('self', symmetrical=False, related_name='parent_questions', blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    from_search = models.BooleanField(default=False)
    left_frame_pinned = models.BooleanField(default=False, verbose_name='Sol frame sabit', db_index=True)
    left_frame_pin_order = models.PositiveIntegerField(default=0, verbose_name='Sol frame sira', db_index=True)
    left_frame_pin_until = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='Sol frame sabit bitis',
        help_text='Bos birakilirsa sabitleme manuel kaldirilana kadar devam eder.',
        db_index=True,
    )
    saveditem = GenericRelation('SavedItem')
    # parent_questions alanını kaldırdık
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='questions')
    users = models.ManyToManyField(
        User, related_name='associated_questions', blank=True
    )
    upvotes = models.IntegerField(default=0)
    downvotes = models.IntegerField(default=0)

    def clean(self):
        from django.core.exceptions import ValidationError
        if self.upvotes and self.upvotes < 0:
            raise ValidationError({'upvotes': 'Upvotes negatif olamaz'})
        if self.downvotes and self.downvotes < 0:
            raise ValidationError({'downvotes': 'Downvotes negatif olamaz'})

    def save(self, *args, **kwargs):
        if not self.slug:
            from django.utils.text import slugify
            import uuid
            base_slug = slugify(self.question_text, allow_unicode=True).strip('-')[:250]
            if not base_slug:
                # If title has only symbols/punctuation, slugify can return empty.
                # Use a short random slug so the question is still reachable.
                base_slug = f"q-{uuid.uuid4().hex[:10]}"
            self.slug = base_slug
            # Eğer slug zaten varsa sonuna unique ID ekle
            counter = 1
            while Question.objects.filter(slug=self.slug).exclude(pk=self.pk).exists():
                suffix = f"-{counter}"
                room = self._meta.get_field("slug").max_length - len(suffix)
                self.slug = base_slug[:room] + suffix
                counter += 1
        super().save(*args, **kwargs)

    def __str__(self):
        return self.question_text

    def is_left_frame_pin_active(self):
        if not self.left_frame_pinned:
            return False
        if self.left_frame_pin_until is None:
            return True
        return self.left_frame_pin_until >= timezone.now()

    def has_subquestions(self):
        return self.subquestions.exists()

    def get_subquestions(self):
        return self.subquestions.all()

    def get_total_subquestions_count(self, visited=None):
        if visited is None:
            visited = set()
        if self.id in visited:
            return 0
        visited.add(self.id)
        count = 0
        for subquestion in self.subquestions.all():
            count += 1  # Doğrudan alt soruyu say
            count += subquestion.get_total_subquestions_count(visited)  # Alt soruların alt sorularını say
        return count

    class Meta:
        ordering = ['created_at']
        indexes = [
            models.Index(fields=['user', '-created_at']),      # User's questions
            models.Index(fields=['-created_at']),              # Homepage questions list
            models.Index(fields=['question_text']),            # Search queries
        ]

class QuestionRelationship(models.Model):
    """
    Kullanıcı-bazlı parent-child soru ilişkisi.
    Her kullanıcının kendi harita bağlantıları var.
    """
    parent = models.ForeignKey('Question', on_delete=models.CASCADE, related_name='child_relationships')
    child = models.ForeignKey('Question', on_delete=models.CASCADE, related_name='parent_relationships')
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='question_relationships')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('parent', 'child', 'user')
        indexes = [
            models.Index(fields=['parent', 'user']),
            models.Index(fields=['child', 'user']),
            models.Index(fields=['user', '-created_at']),
        ]

    def __str__(self):
        return f"{self.user.username}: {self.parent.question_text} → {self.child.question_text}"


class Answer(models.Model):
    objects = ContentQuerySet.as_manager()
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name='answers')
    answer_text = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='answers')
    upvotes = models.IntegerField(default=0)
    downvotes = models.IntegerField(default=0)
    saveditem = GenericRelation('SavedItem')

    def clean(self):
        from django.core.exceptions import ValidationError
        if self.upvotes and self.upvotes < 0:
            raise ValidationError({'upvotes': 'Upvotes negatif olamaz'})
        if self.downvotes and self.downvotes < 0:
            raise ValidationError({'downvotes': 'Downvotes negatif olamaz'})

    class Meta:
        indexes = [
            models.Index(fields=['question', '-created_at']),  # Question detail page ordering
            models.Index(fields=['user', '-created_at']),      # User profile ordering
            models.Index(fields=['-created_at']),              # Homepage random items
        ]

    def __str__(self):
        return f"Answer to {self.question.question_text} by {self.user.username}"

    def get_current_revision(self):
        return self.revisions.filter(is_current=True).select_related('created_by').first()

    def get_revision_count(self):
        return self.revisions.count()

    def get_open_suggestion_count(self):
        return self.git_suggestions.filter(status='open').count()


class EntryReferenceNotice(models.Model):
    """Delivery history; removing a reference does not allow repeated alerts."""

    source = models.ForeignKey(Answer, on_delete=models.CASCADE, related_name='reference_notices_sent')
    target = models.ForeignKey(Answer, on_delete=models.CASCADE, related_name='reference_notices_received')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['source', 'target'], name='unique_entry_reference_notice'),
        ]


class EntryBook(models.Model):
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='entry_books',
    )
    title = models.CharField(max_length=120)
    answers = models.ManyToManyField(
        Answer,
        through='EntryBookItem',
        related_name='entry_books',
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at', '-id']
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'title'],
                name='unique_entry_book_title_per_user',
            ),
        ]
        indexes = [
            models.Index(fields=['user', '-updated_at']),
        ]

    def __str__(self):
        return f'{self.user.username}: {self.title}'


class EntryBookItem(models.Model):
    book = models.ForeignKey(
        EntryBook,
        on_delete=models.CASCADE,
        related_name='items',
    )
    answer = models.ForeignKey(
        Answer,
        on_delete=models.CASCADE,
        related_name='book_items',
    )
    position = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['position', 'id']
        constraints = [
            models.UniqueConstraint(
                fields=['book', 'answer'],
                name='unique_answer_per_entry_book',
            ),
            models.UniqueConstraint(
                fields=['book', 'position'],
                name='unique_position_per_entry_book',
            ),
        ]
        indexes = [
            models.Index(fields=['book', 'position']),
        ]

    def __str__(self):
        return f'{self.book.title} #{self.position}: {self.answer_id}'


class AnswerSuggestion(models.Model):
    STATUS_CHOICES = [
        ('open', 'Bekliyor'),
        ('accepted', 'Kabul edildi'),
        ('rejected', 'Reddedildi'),
        ('outdated', 'Güncelliğini yitirdi'),
    ]

    answer = models.ForeignKey('Answer', on_delete=models.CASCADE, related_name='git_suggestions')
    base_revision = models.ForeignKey('AnswerRevision', on_delete=models.CASCADE, related_name='incoming_suggestions')
    proposed_by = models.ForeignKey(User, on_delete=models.CASCADE, related_name='answer_suggestions')
    proposed_text = models.TextField()
    change_summary = models.CharField(max_length=255, blank=True, default='')
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default='open', db_index=True)
    review_note = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    reviewed_by = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='reviewed_answer_suggestions')
    reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['answer', 'status']),
            models.Index(fields=['proposed_by', '-created_at']),
        ]

    def __str__(self):
        return f"Suggestion #{self.id} for answer #{self.answer_id}"

    def is_outdated_against_current(self):
        current = self.answer.get_current_revision()
        return bool(current and current.id != self.base_revision_id and self.status == 'open')


class AnswerRevision(models.Model):
    SOURCE_CHOICES = [
        ('initial', 'Initial'),
        ('author_edit', 'Author Edit'),
        ('suggestion_merge', 'Suggestion Merge'),
    ]

    answer = models.ForeignKey('Answer', on_delete=models.CASCADE, related_name='revisions')
    parent_revision = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True, related_name='child_revisions')
    base_revision = models.ForeignKey('self', on_delete=models.SET_NULL, null=True, blank=True, related_name='based_revisions')
    accepted_suggestion = models.ForeignKey('AnswerSuggestion', on_delete=models.SET_NULL, null=True, blank=True, related_name='accepted_into_revisions')
    created_by = models.ForeignKey(User, on_delete=models.CASCADE, related_name='answer_revisions')
    content = models.TextField()
    revision_no = models.PositiveIntegerField()
    source = models.CharField(max_length=24, choices=SOURCE_CHOICES, default='author_edit')
    change_summary = models.CharField(max_length=255, blank=True, default='')
    is_current = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-revision_no', '-created_at']
        unique_together = ('answer', 'revision_no')
        indexes = [
            models.Index(fields=['answer', 'is_current']),
            models.Index(fields=['answer', '-created_at']),
            models.Index(fields=['created_by', '-created_at']),
        ]

    def __str__(self):
        return f"Answer #{self.answer_id} r{self.revision_no}"


class AnswerRevisionApproval(models.Model):
    STATUS_CHOICES = [
        ('pending', 'Pending'),
        ('approved', 'Approved'),
        ('rejected', 'Rejected'),
    ]

    revision = models.ForeignKey('AnswerRevision', on_delete=models.CASCADE, related_name='approvals')
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='answer_revision_approvals')
    status = models.CharField(max_length=12, choices=STATUS_CHOICES, default='pending', db_index=True)
    note = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    responded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['created_at', 'user__username']
        unique_together = ('revision', 'user')
        indexes = [
            models.Index(fields=['revision', 'status']),
            models.Index(fields=['user', 'status']),
        ]

    def __str__(self):
        return f"r{self.revision.revision_no} · {self.user.username} · {self.status}"

class Message(models.Model):
    MESSAGE_TYPES = (
        ('normal', 'Normal'),
        ('mention', 'Mention'),
        ('system', 'System'),
    )

    sender = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name='sent_messages'
    )
    recipient = models.ForeignKey(
        User, on_delete=models.CASCADE, related_name='received_messages'
    )
    body = models.TextField()
    timestamp = models.DateTimeField(default=timezone.now)
    is_read = models.BooleanField(default=False)
    message_type = models.CharField(max_length=10, choices=MESSAGE_TYPES, default='normal')

    # Mention için ilgili answer/question linki
    related_answer = models.ForeignKey('Answer', on_delete=models.CASCADE, null=True, blank=True)
    related_question = models.ForeignKey('Question', on_delete=models.CASCADE, null=True, blank=True)

    class Meta:
        indexes = [
            models.Index(fields=['recipient', 'is_read']),
        ]

    def __str__(self):
        return f"{self.sender.username} -> {self.recipient.username}: {self.body[:20]}"


class OnlineChatMessage(models.Model):
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='online_chat_messages'
    )
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']
        indexes = [
            models.Index(fields=['created_at']),
            models.Index(fields=['user', 'created_at']),
        ]

    def __str__(self):
        return f"{self.user.username}: {self.body[:24]}"

class StartingQuestion(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='starting_questions')
    question = models.ForeignKey(
        Question, on_delete=models.CASCADE, related_name='starter_users'
    )

    def __str__(self):
        return f"{self.user.username} - {self.question.question_text}"

class SavedItem(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveIntegerField()
    content_object = GenericForeignKey('content_type', 'object_id')
    saved_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('user', 'content_type', 'object_id')
        indexes = [
            models.Index(fields=['content_type', 'object_id'], name='saved_target_idx'),
            models.Index(fields=['user', '-saved_at', '-id'], name='saved_user_time_idx'),
        ]

    def save(self, *args, **kwargs):
        if not self.content_type and not self.object_id:
            if hasattr(self, 'question'):
                self.content_type = ContentType.objects.get_for_model(Question)
                self.object_id = self.question.id
            elif hasattr(self, 'answer'):
                self.content_type = ContentType.objects.get_for_model(Answer)
                self.object_id = self.answer.id
        super(SavedItem, self).save(*args, **kwargs)


class SavedCollection(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='saved_collections')
    name = models.CharField(max_length=80)
    description = models.CharField(max_length=160, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('user', 'name')
        ordering = ['name', 'id']
        indexes = [
            models.Index(fields=['user', 'name']),
        ]

    def __str__(self):
        return f"{self.user.username} / {self.name}"


class SavedCollectionItem(models.Model):
    collection = models.ForeignKey(SavedCollection, on_delete=models.CASCADE, related_name='items')
    saved_item = models.ForeignKey(SavedItem, on_delete=models.CASCADE, related_name='collection_links')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('collection', 'saved_item')
        indexes = [
            models.Index(fields=['collection', 'created_at']),
            models.Index(fields=['saved_item']),
        ]

    def save(self, *args, **kwargs):
        if self.collection.user_id != self.saved_item.user_id:
            raise ValueError('Collection and saved item must belong to the same user.')
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.collection.name} -> {self.saved_item_id}"


class ContentReport(models.Model):
    REASON_CHOICES = [
        ('spam', 'Spam'),
        ('abuse', 'Hakaret / Saldırgan içerik'),
        ('offtopic', 'Konu dışı'),
        ('misinfo', 'Yanıltıcı / sorunlu içerik'),
        ('copyright', 'Telif ihlali'),
        ('other', 'Diğer'),
    ]

    STATUS_CHOICES = [
        ('open', 'Açık'),
        ('reviewed', 'İncelendi'),
        ('dismissed', 'Reddedildi'),
        ('actioned', 'İşlem uygulandı'),
    ]

    reporter = models.ForeignKey(User, on_delete=models.CASCADE, related_name='content_reports')
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveIntegerField()
    content_object = GenericForeignKey('content_type', 'object_id')
    reason = models.CharField(max_length=24, choices=REASON_CHOICES)
    details = models.TextField(blank=True, default='')
    status = models.CharField(max_length=16, choices=STATUS_CHOICES, default='open', db_index=True)
    reviewed_by = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_content_reports'
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    resolution_note = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ('reporter', 'content_type', 'object_id')
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['status', '-created_at']),
            models.Index(fields=['content_type', 'object_id']),
            models.Index(fields=['reporter', '-created_at']),
        ]

    def __str__(self):
        return f"{self.reporter.username} -> {self.content_type.model}:{self.object_id} ({self.reason})"

class Vote(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    value = models.IntegerField()  # +1 or -1

    # New fields made non-nullable
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveIntegerField()
    content_object = GenericForeignKey('content_type', 'object_id')

    # Remove old fields
    # question = models.ForeignKey('Question', on_delete=models.CASCADE, null=True, blank=True)
    # answer = models.ForeignKey('Answer', on_delete=models.CASCADE, null=True, blank=True)

    class Meta:
        unique_together = ('user', 'content_type', 'object_id')

class PinnedEntry(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    answer = models.ForeignKey(Answer, on_delete=models.CASCADE, null=True, blank=True)

    def __str__(self):
        return f"PinnedEntry of {self.user.username}"

class Entry(models.Model):
    # Soru ve yanıtları temsil eden soyut bir model
    content_type = models.ForeignKey(ContentType, on_delete=models.CASCADE)
    object_id = models.PositiveIntegerField()
    content_object = GenericForeignKey('content_type', 'object_id')

class RandomSentence(models.Model):
    sentence = models.CharField(max_length=280)
    ignored_by = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name='ignored_random_sentences'
    )
    upvotes = models.IntegerField(default=0)
    downvotes = models.IntegerField(default=0)

    def __str__(self):
        return self.sentence[:50]
    
class Poll(models.Model):
    question_text = models.CharField(max_length=255)
    created_by = models.ForeignKey(User, on_delete=models.CASCADE)
    created_at = models.DateTimeField(auto_now_add=True)
    end_date = models.DateTimeField()
    is_anonymous = models.BooleanField(default=True)
    # İlgili başlık soru modeliyle ilişki (eğer önceden Question modeli tanımlandıysa)
    related_question = models.ForeignKey('Question', on_delete=models.SET_NULL, null=True, blank=True)

    def is_active(self):
        return timezone.now() < self.end_date

    def duration_ok(self):
        # 1 yıldan uzun mu kontrol et
        return self.end_date <= (self.created_at + datetime.timedelta(days=365))

    def __str__(self):
        return self.question_text

class PollOption(models.Model):
    poll = models.ForeignKey(Poll, on_delete=models.CASCADE, related_name='options')
    option_text = models.CharField(max_length=255)

    def __str__(self):
        return f"{self.poll.question_text} - {self.option_text}"

    @property
    def votes_count(self):
        return self.votes.count()

class PollVote(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    option = models.ForeignKey(PollOption, on_delete=models.CASCADE, related_name='votes')
    voted_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('user', 'option')

    def __str__(self):
        return f"{self.user.username} -> {self.option.option_text}"
    

class Definition(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='definitions')
    question = models.ForeignKey('Question', on_delete=models.CASCADE, related_name='definitions')
    definition_text = models.TextField(max_length=1000)
    created_at = models.DateTimeField(auto_now_add=True)
    answer = models.OneToOneField('Answer', on_delete=models.CASCADE, null=True, blank=True)

    def __str__(self):
        try:
            return f"{self.question.question_text} / {self.user.username}"
        except Question.DoesNotExist:
            return f"Tanım #{self.id} (Başlık silinmiş)"
    
class Reference(models.Model):
    author_surname = models.CharField(max_length=100, verbose_name="Yazar Soyadı")
    author_name = models.CharField(max_length=100, verbose_name="Yazar Adı")
    year = models.PositiveIntegerField(verbose_name="Yıl")
    metin_ismi = models.CharField(
        max_length=255,
        blank=True,
        null=True,
        verbose_name="Metin İsmi"
    )
    rest = models.TextField(max_length=2000, verbose_name="Künyenin Kalanı")
    abbreviation = models.CharField(
        max_length=255,
        blank=True,
        null=True,
        verbose_name="Kısaltma (Opsiyonel)"
    )
    created_by = models.ForeignKey(User, on_delete=models.CASCADE, related_name='references')

    def __str__(self):
        # Çoklu yazarları düzgün formatla: "Dumézil, Georges; Ceminay, Cem"
        surnames = [s.strip() for s in self.author_surname.split(';') if s.strip()]
        names = [n.strip() for n in self.author_name.split(';') if n.strip()]

        authors = []
        for i in range(max(len(surnames), len(names))):
            surname = surnames[i] if i < len(surnames) else ''
            name = names[i] if i < len(names) else ''
            if surname or name:
                authors.append(f"{surname}, {name}".strip(', '))

        author_str = '; '.join(authors)
        metin = f", {self.metin_ismi}" if self.metin_ismi else ""
        return f"{author_str} ({self.year}){metin}"

    def get_usage_count(self):
        """
        Answer modelindeki answer_text alanında,
        hem (kaynak:REF_ID[, sayfa:NUM]) hem de kısa form (k:REF_ID[ s:NUM])
        şeklinde geçen ifadeleri sayar.
        """
        from .models import Answer  # Lokal import döngüsel importları önlemek için.
        from django.db.models import Q

        pattern = re.compile(
            r'\((?:kaynak|k):{}(?:(?:,\s*sayfa:[^)]+)|(?:\s*s:[^)]+))?\)'.format(self.id)
        )
        count = 0
        # İlk filtre, answer_text içerisinde "(kaynak:REF_ID" veya "(k:REF_ID" ifadesi geçiyorsa getiriyor
        answers = Answer.objects.filter(
            Q(answer_text__icontains=f"(kaynak:{self.id}") | Q(answer_text__icontains=f"(k:{self.id}")
        )
        for answer in answers:
            matches = pattern.findall(answer.answer_text)
            count += len(matches)
        return count


class ReferenceUsage(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='reference_history')
    event_id = models.UUIDField()
    context_id = models.UUIDField(db_index=True)
    reference = models.ForeignKey(Reference, null=True, on_delete=models.SET_NULL)
    reference_number = models.PositiveIntegerField()
    citation = models.TextField()
    page = models.CharField(max_length=100, blank=True)
    title = models.CharField(max_length=200, blank=True)
    draft = models.ForeignKey('Kenarda', null=True, blank=True, on_delete=models.SET_NULL)
    answer = models.ForeignKey('Answer', null=True, blank=True, on_delete=models.SET_NULL)
    status = models.CharField(max_length=12, default='writing', choices=[
        ('writing', 'Yazılıyor'), ('draft', 'Taslak'), ('published', 'Yayımlandı'),
    ])
    created_at = models.DateTimeField(auto_now_add=True)
    removed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at', '-pk']
        constraints = [models.UniqueConstraint(fields=['user', 'event_id'], name='reference_usage_event_unique')]
        indexes = [models.Index(fields=['user', '-created_at'], name='reference_history_user_time')]


class LibraryFile(models.Model):
    title = models.CharField(max_length=200, verbose_name="Baslik")
    description = models.TextField(blank=True, verbose_name="Aciklama")
    file = models.FileField(upload_to='library_files/', verbose_name="Dosya")
    uploaded_by = models.ForeignKey(User, on_delete=models.CASCADE, related_name='library_files')
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-uploaded_at']

    def filename(self):
        return os.path.basename(self.file.name)

    def human_size(self):
        size = getattr(self.file, 'size', 0) or 0
        for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
            if size < 1024 or unit == 'TB':
                return f"{size:.1f} {unit}"
            size = size / 1024.0
        return "0 B"

    def get_usage_count(self):
        """
        Answer modelindeki answer_text alanında,
        hem (kaynak:REF_ID[, sayfa:NUM]) hem de kısa form (k:REF_ID[ s:NUM])
        şeklinde geçen ifadeleri sayar.
        """
        from .models import Answer  # Lokal import döngüsel importları önlemek için.
        from django.db.models import Q

        pattern = re.compile(
            r'\((?:kaynak|k):{}(?:(?:,\s*sayfa:[^)]+)|(?:\s*s:[^)]+))?\)'.format(self.id)
        )
        count = 0
        # İlk filtre, answer_text içerisinde "(kaynak:REF_ID" veya "(k:REF_ID" ifadesi geçiyorsa getiriyor
        answers = Answer.objects.filter(
            Q(answer_text__icontains=f"(kaynak:{self.id}") | Q(answer_text__icontains=f"(k:{self.id}")
        )
        for answer in answers:
            matches = pattern.findall(answer.answer_text)
            count += len(matches)
        return count

class IATResult(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    test_type = models.CharField(
        max_length=20,
        choices=[('gender', 'Cinsiyet'), ('ethnicity', 'Etnisite')]
    )
    dscore = models.FloatField()
    bias_side = models.CharField(max_length=20)
    errors = models.IntegerField()
    avg_rt = models.FloatField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.user.username} - {self.test_type} - {self.dscore:.2f}"


class Kenarda(models.Model):
    DRAFT_SOURCE_CHOICES = [
        ('starting_question', 'Başlangıç Sorusu'),
        ('question_from_search', 'Aramadan Soru'),
        ('answer_edit', 'Yanıt Düzenleme'),
    ]

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="kenardalar")
    question = models.ForeignKey('Question', on_delete=models.CASCADE, null=True, blank=True, related_name="kenarda_taslaklar")
    answer = models.ForeignKey('Answer', on_delete=models.CASCADE, null=True, blank=True, related_name="kenarda_edits")  # Var olan yanıtın düzenleme taslağı
    title = models.CharField(max_length=200, blank=True, null=True)
    content = models.TextField()
    draft_source = models.CharField(max_length=30, choices=DRAFT_SOURCE_CHOICES, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    is_sent = models.BooleanField(default=False)

    def __str__(self):
        if self.answer:
            return f"[Düzenleme] {self.answer.question.question_text}"
        return f"{self.title or (self.question.question_text if self.question else '[Başlıksız]')}"

class CikisTesti(models.Model):
    owner = models.ForeignKey(User, on_delete=models.CASCADE, related_name="cikis_testleri")
    title = models.CharField(max_length=200)
    cikis_dogrusu = models.PositiveIntegerField(null=True, blank=True)  # Sonradan ayarlanabilir
    created_at = models.DateTimeField(auto_now_add=True)

    def soru_sayisi(self):
        return self.sorular.count()
    
    def __str__(self):
        return self.title

class CikisTestiSoru(models.Model):
    test = models.ForeignKey(CikisTesti, on_delete=models.CASCADE, related_name="sorular")
    question_text = models.TextField()
    order = models.PositiveIntegerField(default=0)
    # Doğru şık (her zaman ilgili sorunun şıkları arasında olmalı)
    correct_option = models.ForeignKey(
        'CikisTestiSik',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='+'
    )

    def __str__(self):
        return self.question_text

class CikisTestiSik(models.Model):
    soru = models.ForeignKey(CikisTestiSoru, on_delete=models.CASCADE, related_name="siklar")
    text = models.TextField()
    order = models.PositiveIntegerField(default=0)

    def __str__(self):
        return self.text[:40]
    

class CikisTestiResult(models.Model):
    test = models.ForeignKey(CikisTesti, on_delete=models.CASCADE, related_name="sonuclar")
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    completed_at = models.DateTimeField(auto_now_add=True)
    dogru_sayisi = models.PositiveIntegerField()
    toplam_soru = models.PositiveIntegerField()
    cikis_dogrusu_uydu = models.BooleanField()

    def __str__(self):
        return f"{self.user.username} - {self.test.title} sonucu"


class DelphoiProphecy(models.Model):
    TYPE_CHOICES = (
        ('positive', 'Pozitif'),
        ('negative', 'Negatif'),
    )
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name='delphoi_prophecies')
    type = models.CharField(max_length=8, choices=TYPE_CHOICES)
    text = models.TextField(max_length=300)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

class DelphoiRequest(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE)
    question = models.ForeignKey(Question, on_delete=models.CASCADE)
    requested_at = models.DateTimeField(auto_now_add=True)
    class Meta:
        unique_together = ('user', 'requested_at', 'question')

class Hashtag(models.Model):
    name = models.CharField(max_length=100, unique=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"#{self.name}"

    def get_usage_count(self):
        """Returns total usage count from answers and questions"""
        return self.answers.count() + self.questions.count()

    def get_recent_answers(self, limit=20):
        """Returns recent answers containing this hashtag"""
        return self.answers.select_related('user', 'question').order_by('-created_at')[:limit]

    class Meta:
        ordering = ['-created_at']

class HashtagUsage(models.Model):
    """Track hashtag usage in answers and questions"""
    hashtag = models.ForeignKey(Hashtag, on_delete=models.CASCADE, related_name='usages')
    answer = models.ForeignKey(Answer, on_delete=models.CASCADE, null=True, blank=True, related_name='hashtags')
    question = models.ForeignKey(Question, on_delete=models.CASCADE, null=True, blank=True, related_name='hashtags')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        indexes = [
            models.Index(fields=['hashtag', '-created_at']),
        ]

    def __str__(self):
        if self.answer:
            return f"#{self.hashtag.name} in answer {self.answer.id}"
        return f"#{self.hashtag.name} in question {self.question.id}"


# ========== SIGNALS FOR MENTIONS AND HASHTAGS ==========

@receiver(post_save, sender=Answer)
def process_answer_mentions_and_hashtags(sender, instance, created, raw=False, **kwargs):
    """
    Process mentions and hashtags when an answer is created or updated
    """
    from .utils import process_hashtags
    if raw:
        return

    # Process hashtags (both create and update)
    process_hashtags(answer=instance)


@receiver(post_save, sender=Question)
def process_question_hashtags(sender, instance, created, **kwargs):
    """
    Process hashtags when a question is created or updated
    """
    from .utils import process_hashtags
    process_hashtags(question=instance)


@receiver(post_delete, sender=Answer)
def cleanup_answer_hashtags(sender, instance, **kwargs):
    """
    Clean up hashtag usages when answer is deleted
    """
    HashtagUsage.objects.filter(answer=instance).delete()


@receiver(post_delete, sender=Question)
def cleanup_question_hashtags(sender, instance, **kwargs):
    """
    Clean up hashtag usages when question is deleted
    """
    HashtagUsage.objects.filter(question=instance).delete()


# ========== FOLLOW SYSTEM MODELS ==========

class QuestionFollow(models.Model):
    """Track users following specific questions"""
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='followed_questions')
    question = models.ForeignKey(Question, on_delete=models.CASCADE, related_name='followers')
    followed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('user', 'question')
        ordering = ['-followed_at']
        indexes = [
            models.Index(fields=['user', '-followed_at']),
            models.Index(fields=['question', '-followed_at']),
        ]

    def __str__(self):
        return f"{self.user.username} follows {self.question.question_text}"


class AnswerFollow(models.Model):
    """Track users following specific answers"""
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='followed_answers')
    answer = models.ForeignKey(Answer, on_delete=models.CASCADE, related_name='followers')
    followed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('user', 'answer')
        ordering = ['-followed_at']
        indexes = [
            models.Index(fields=['user', '-followed_at']),
            models.Index(fields=['answer', '-followed_at']),
        ]

    def __str__(self):
        return f"{self.user.username} follows answer {self.answer.id}"


# ========== NOTIFICATION SYSTEM ==========

class Notification(models.Model):
    """Unified notification system for all user notifications"""
    NOTIFICATION_TYPES = (
        ('mention', 'Mention'),                    # @username mention
        ('entry_reference', 'Entry Reference'),    # #entry_id reference
        ('new_answer', 'New Answer'),              # New answer to followed question
        ('answer_update', 'Answer Update'),        # Update to followed answer
        ('question_update', 'Question Update'),    # Update to followed question
        ('new_subquestion', 'New Subquestion'),    # New subquestion to followed question
        ('followed_user_entry', 'Followed User Entry'),  # Entry from followed user
        ('new_follower', 'New Follower'),          # Someone followed you
        ('question_follow', 'Question Follow'),    # Someone followed your question
        ('answer_vote', 'Answer Vote'),            # Someone voted on your answer
        ('answer_save', 'Answer Save'),            # Someone saved your answer
        ('answer_suggestion', 'Answer Suggestion'),# Someone suggested an edit to your answer
        ('suggestion_result', 'Suggestion Result'),# Your suggestion was accepted/rejected
        ('revision_review', 'Revision Review'),    # Contributor review request for a new revision
        ('habit_reminder', 'Habit Reminder'),      # Due habit reminder
        ('system', 'System'),                      # System notifications
        ('content_report', 'İçerik Raporu'),
    )

    recipient = models.ForeignKey(User, on_delete=models.CASCADE, related_name='notifications')
    sender = models.ForeignKey(User, on_delete=models.CASCADE, null=True, blank=True, related_name='sent_notifications')

    notification_type = models.CharField(max_length=20, choices=NOTIFICATION_TYPES)
    message = models.TextField()

    # Related objects (optional, depending on notification type)
    related_question = models.ForeignKey(Question, on_delete=models.CASCADE, null=True, blank=True)
    related_answer = models.ForeignKey(Answer, on_delete=models.CASCADE, null=True, blank=True)
    related_suggestion = models.ForeignKey(
        AnswerSuggestion,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='notifications',
    )
    related_habit = models.ForeignKey(
        'Habit',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='notifications',
    )
    related_report = models.ForeignKey(
        ContentReport, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='notifications',
    )

    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['recipient', '-created_at']),
            models.Index(fields=['recipient', 'is_read', '-created_at']),
        ]

    def __str__(self):
        return f"{self.notification_type} notification for {self.recipient.username}"

    def mark_as_read(self):
        """Mark this notification as read"""
        if not self.is_read:
            self.is_read = True
            self.save(update_fields=['is_read'])

    @classmethod
    def create_mention_notification(cls, recipient, sender, answer=None, question=None):
        """Create a mention notification"""
        if answer:
            message = f"{sender.username} seni bir yanıtta bahsetti: {answer.question.question_text}"
            return cls.objects.create(
                recipient=recipient,
                sender=sender,
                notification_type='mention',
                message=message,
                related_answer=answer,
                related_question=answer.question
            )
        elif question:
            message = f"{sender.username} seni bir başlıkta bahsetti: {question.question_text}"
            return cls.objects.create(
                recipient=recipient,
                sender=sender,
                notification_type='mention',
                message=message,
                related_question=question
            )

    @classmethod
    def create_new_answer_notification(cls, recipient, answer):
        """Create notification for new answer to followed question"""
        message = f"{answer.user.username} takip ettiğin başlığa yanıt verdi: {answer.question.question_text}"
        return cls.objects.create(
            recipient=recipient,
            sender=answer.user,
            notification_type='new_answer',
            message=message,
            related_answer=answer,
            related_question=answer.question
        )

    @classmethod
    def create_answer_update_notification(cls, recipient, answer):
        """Create notification for update to followed answer"""
        message = f"{answer.user.username} takip ettiğin yanıtı güncelledi"
        return cls.objects.create(
            recipient=recipient,
            sender=answer.user,
            notification_type='answer_update',
            message=message,
            related_answer=answer,
            related_question=answer.question
        )

    @classmethod
    def create_question_update_notification(cls, recipient, question):
        """Create notification for update to followed question"""
        message = f"{question.user.username} takip ettiğin başlığı güncelledi: {question.question_text}"
        return cls.objects.create(
            recipient=recipient,
            sender=question.user,
            notification_type='question_update',
            message=message,
            related_question=question
        )

    @classmethod
    def create_new_subquestion_notification(cls, recipient, subquestion, parent_question, actor=None):
        """Create notification for new subquestion to followed question"""
        actor = actor or subquestion.user
        message = f"{actor.username} takip ettiğin başlığa alt başlık ekledi: {subquestion.question_text}"
        return cls.objects.create(
            recipient=recipient,
            sender=actor,
            notification_type='new_subquestion',
            message=message,
            related_question=subquestion
        )

    @classmethod
    def create_followed_user_entry_notification(cls, recipient, answer):
        """Create notification for new entry from followed user"""
        message = f"{answer.user.username} yeni bir entry girdi: {answer.question.question_text}"
        return cls.objects.create(
            recipient=recipient,
            sender=answer.user,
            notification_type='followed_user_entry',
            message=message,
            related_answer=answer,
            related_question=answer.question
        )

    @classmethod
    def create_new_follower_notification(cls, recipient, follower):
        """Create notification when someone follows you"""
        message = f"{follower.username} seni takip etmeye başladı"
        return cls.objects.create(
            recipient=recipient,
            sender=follower,
            notification_type='new_follower',
            message=message
        )

    @classmethod
    def create_question_follow_notification(cls, recipient, follower, question):
        """Create notification when someone follows your question"""
        message = f"{follower.username} başlığını takip etmeye başladı: {question.question_text}"
        return cls.objects.create(
            recipient=recipient,
            sender=follower,
            notification_type='question_follow',
            message=message,
            related_question=question
        )

    @classmethod
    def create_answer_vote_notification(cls, recipient, sender, answer, value):
        """Create notification when someone upvotes/downvotes your answer"""
        if value == 1:
            verb = "beğendi"
        elif value == -1:
            verb = "beğenmedi"
        else:
            return None

        message = f"{sender.username} yanıtını {verb}: {answer.question.question_text}"
        return cls.objects.create(
            recipient=recipient,
            sender=sender,
            notification_type='answer_vote',
            message=message,
            related_answer=answer,
            related_question=answer.question
        )

    @classmethod
    def create_answer_save_notification(cls, recipient, sender, answer):
        """Create notification when someone saves your answer"""
        message = f"{sender.username} yanıtını kaydetti: {answer.question.question_text}"
        return cls.objects.create(
            recipient=recipient,
            sender=sender,
            notification_type='answer_save',
            message=message,
            related_answer=answer,
            related_question=answer.question
        )

    @classmethod
    def create_answer_suggestion_notification(cls, recipient, sender, suggestion):
        """Create notification when someone suggests an edit for your answer"""
        answer = suggestion.answer
        message = f"{sender.username} yanıtın için bir düzeltme önerisi gönderdi: {answer.question.question_text}"
        return cls.objects.create(
            recipient=recipient,
            sender=sender,
            notification_type='answer_suggestion',
            message=message,
            related_answer=answer,
            related_question=answer.question,
            related_suggestion=suggestion,
        )

    @classmethod
    def create_suggestion_result_notification(cls, recipient, sender, suggestion, result):
        """Create notification when your suggestion is accepted or rejected"""
        answer = suggestion.answer
        result_messages = {
            'accepted': 'kabul etti',
            'rejected': 'reddetti',
            'outdated': 'yanıt değiştiği için güncelliğini yitirmiş olarak kapattı',
        }
        verb = result_messages.get(result, 'sonuçlandırdı')
        message = f"{sender.username}, önerdiğin düzeltmeyi {verb}: {answer.question.question_text}"
        return cls.objects.create(
            recipient=recipient,
            sender=sender,
            notification_type='suggestion_result',
            message=message,
            related_answer=answer,
            related_question=answer.question,
            related_suggestion=suggestion,
        )

    def get_target_url(self):
        from django.urls import reverse

        if self.notification_type == 'content_report':
            if self.related_report_id:
                return reverse('report_review', args=[self.related_report_id])
            return reverse('report_inbox')
        if self.related_suggestion_id and self.notification_type in {
            'answer_suggestion',
            'suggestion_result',
        }:
            return reverse(
                'answer_suggestion_detail',
                args=[self.related_suggestion_id],
            )
        if self.notification_type == 'answer_suggestion':
            return f"{reverse('correction_inbox')}?view=incoming"
        if self.notification_type == 'suggestion_result':
            return f"{reverse('correction_inbox')}?view=outgoing"
        if self.notification_type == 'revision_review' and self.related_answer_id:
            return reverse('answer_git_history', args=[self.related_answer_id])
        if self.notification_type == 'habit_reminder':
            return reverse('habit_tracker')
        if self.notification_type == 'entry_reference' and self.related_answer_id:
            return reverse('entry_permalink', args=[self.related_answer_id])
        if self.related_question_id:
            target = reverse('question_detail', args=[self.related_question.slug])
            if self.related_answer_id:
                return f'{target}#answer-{self.related_answer_id}'
            return target
        return reverse('notification_list')

    @classmethod
    def create_revision_review_notification(cls, recipient, sender, answer, revision):
        """Create notification when a contributor needs to review a new published revision"""
        message = (
            f"{sender.username}, katkı verdiğin yanıtta yeni bir sürüm yayınladı: "
            f"{answer.question.question_text} (r{revision.revision_no})"
        )
        return cls.objects.create(
            recipient=recipient,
            sender=sender,
            notification_type='revision_review',
            message=message,
            related_answer=answer,
            related_question=answer.question
        )


# ========== SIGNALS FOR FOLLOW NOTIFICATIONS ==========

@receiver(post_save, sender=Answer)
def notify_question_followers_on_new_answer(sender, instance, created, raw=False, **kwargs):
    """Notify followers when a new answer is added to a question they follow"""
    if raw:
        return
    if created:
        # Get all users following this question
        followers = QuestionFollow.objects.filter(
            question=instance.question
        ).exclude(user=instance.user).select_related('user')

        # Create notifications for each follower
        for follow in followers:
            Notification.create_new_answer_notification(
                recipient=follow.user,
                answer=instance
            )
    elif getattr(instance, '_notification_content_changed', False):
        # Answer was updated - notify answer followers
        followers = AnswerFollow.objects.filter(
            answer=instance
        ).exclude(user=instance.user).select_related('user')

        for follow in followers:
            Notification.create_answer_update_notification(
                recipient=follow.user,
                answer=instance
            )


@receiver(post_save, sender=Question)
def notify_question_followers_on_update(sender, instance, created, raw=False, **kwargs):
    """Notify followers when a question is updated"""
    if not raw and not created and getattr(instance, '_notification_content_changed', False):
        # Question was updated
        followers = QuestionFollow.objects.filter(
            question=instance
        ).exclude(user=instance.user).select_related('user')

        for follow in followers:
            Notification.create_question_update_notification(
                recipient=follow.user,
                question=instance
            )


@receiver(post_save, sender=Answer)
def notify_user_followers_on_new_entry(sender, instance, created, **kwargs):
    """Notify followers when a followed user posts a new entry"""
    if created:
        try:
            author_profile = instance.user.userprofile
            # Get all users following this author
            followers = author_profile.followers.all()

            for follower_profile in followers:
                Notification.create_followed_user_entry_notification(
                    recipient=follower_profile.user,
                    answer=instance
                )
        except UserProfile.DoesNotExist:
            pass


# ==================== MANTIK DERSİ İLERLEMESİ ====================

class LogicLessonProgress(models.Model):
    STATUS_NOT_STARTED = 'not_started'
    STATUS_STARTED = 'started'
    STATUS_COMPLETED = 'completed'
    STATUS_CHOICES = [
        (STATUS_NOT_STARTED, 'Başlanmadı'),
        (STATUS_STARTED, 'Devam ediyor'),
        (STATUS_COMPLETED, 'Tamamlandı'),
    ]

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='logic_lesson_progress',
    )
    lesson_slug = models.CharField(max_length=120)
    status = models.CharField(
        max_length=16,
        choices=STATUS_CHOICES,
        default=STATUS_NOT_STARTED,
    )
    last_score = models.PositiveSmallIntegerField(
        default=0,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    best_score = models.PositiveSmallIntegerField(
        default=0,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
    )
    attempt_count = models.PositiveIntegerField(default=0)
    started_at = models.DateTimeField(auto_now_add=True)
    last_opened_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-last_opened_at']
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'lesson_slug'],
                name='unique_logic_progress_per_user_lesson',
            ),
        ]
        indexes = [
            models.Index(fields=['user', 'status']),
            models.Index(fields=['user', '-last_opened_at']),
        ]
        verbose_name = 'Mantık dersi ilerlemesi'
        verbose_name_plural = 'Mantık dersi ilerlemeleri'

    def __str__(self):
        return f'{self.user.username} · {self.lesson_slug} · {self.status}'


# ==================== ALIŞKANLIK TAKİBİ ====================

class Habit(models.Model):
    FREQUENCY_DAILY = 'daily'
    FREQUENCY_CUSTOM = 'custom'
    FREQUENCY_CHOICES = [
        (FREQUENCY_DAILY, 'Her gün'),
        (FREQUENCY_CUSTOM, 'Belirli günler'),
    ]

    ICON_CHOICES = [
        ('check2-circle', 'Genel'),
        ('bullseye', 'Hedef'),
        ('star', 'Yıldız'),
        ('trophy', 'Başarı'),
        ('lightning-charge', 'Enerji'),
        ('book', 'Okuma'),
        ('journal-check', 'Çalışma'),
        ('mortarboard', 'Eğitim'),
        ('lightbulb', 'Öğrenme'),
        ('code-slash', 'Kodlama'),
        ('translate', 'Dil'),
        ('droplet', 'Su'),
        ('activity', 'Hareket'),
        ('bicycle', 'Bisiklet'),
        ('sun', 'Sabah'),
        ('moon-stars', 'Uyku'),
        ('alarm', 'Saat'),
        ('calendar-check', 'Plan'),
        ('heart-pulse', 'Sağlık'),
        ('pencil', 'Yazma'),
        ('briefcase', 'İş'),
        ('palette', 'Sanat'),
        ('music-note-beamed', 'Müzik'),
        ('camera', 'Fotoğraf'),
        ('brush', 'Üretim'),
        ('controller', 'Oyun'),
        ('cup-hot', 'Mola'),
        ('people', 'Sosyal'),
        ('house-heart', 'Ev'),
        ('wallet2', 'Bütçe'),
        ('piggy-bank', 'Birikim'),
        ('basket', 'Alışveriş'),
        ('egg-fried', 'Beslenme'),
        ('emoji-smile', 'İyi oluş'),
        ('flower1', 'Bakım'),
        ('tree', 'Denge'),
    ]

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='habits',
    )
    name = models.CharField(max_length=80)
    description = models.CharField(max_length=240, blank=True)
    color = models.CharField(max_length=7, default='#2F6B4F')
    icon = models.CharField(max_length=24, choices=ICON_CHOICES, default='check2-circle')
    frequency = models.CharField(
        max_length=12,
        choices=FREQUENCY_CHOICES,
        default=FREQUENCY_DAILY,
    )
    schedule_days = models.JSONField(default=list, blank=True)
    target = models.PositiveSmallIntegerField(
        default=1,
        validators=[MinValueValidator(1), MaxValueValidator(999)],
    )
    unit = models.CharField(max_length=18, default='kez')
    start_date = models.DateField(default=timezone.localdate)
    reminder_enabled = models.BooleanField(default=False)
    reminder_time = models.TimeField(null=True, blank=True)
    position = models.PositiveSmallIntegerField(default=0)
    is_archived = models.BooleanField(default=False)
    archived_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['position', 'created_at']
        indexes = [
            models.Index(fields=['user', 'is_archived', 'position']),
            models.Index(fields=['user', 'start_date']),
        ]
        verbose_name = 'Alışkanlık'
        verbose_name_plural = 'Alışkanlıklar'

    def __str__(self):
        return f'{self.user.username} · {self.name}'

    def is_scheduled_for(self, selected_date):
        if selected_date < self.start_date:
            return False
        if self.frequency == self.FREQUENCY_DAILY:
            return True
        return selected_date.weekday() in {
            day for day in self.schedule_days if isinstance(day, int) and 0 <= day <= 6
        }


class HabitEntry(models.Model):
    habit = models.ForeignKey(
        Habit,
        on_delete=models.CASCADE,
        related_name='entries',
    )
    date = models.DateField()
    value = models.PositiveIntegerField(default=0)
    target = models.PositiveIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(1), MaxValueValidator(9999)],
    )
    note = models.CharField(max_length=240, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-date']
        constraints = [
            models.UniqueConstraint(
                fields=['habit', 'date'],
                name='unique_habit_entry_per_day',
            ),
        ]
        indexes = [
            models.Index(fields=['habit', '-date']),
        ]
        verbose_name = 'Alışkanlık kaydı'
        verbose_name_plural = 'Alışkanlık kayıtları'

    def __str__(self):
        return f'{self.habit.name} · {self.date} · {self.value}'

    @property
    def effective_target(self):
        return self.target or self.habit.target


class HabitReminderDelivery(models.Model):
    habit = models.ForeignKey(
        Habit,
        on_delete=models.CASCADE,
        related_name='reminder_deliveries',
    )
    date = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date', '-created_at']
        constraints = [
            models.UniqueConstraint(
                fields=['habit', 'date'],
                name='unique_habit_reminder_delivery_per_day',
            ),
        ]
        indexes = [
            models.Index(fields=['habit', '-date']),
        ]
        verbose_name = 'Alışkanlık hatırlatma teslimi'
        verbose_name_plural = 'Alışkanlık hatırlatma teslimleri'

    def __str__(self):
        return f'{self.habit.name} · {self.date}'


class MoneyCategory(models.Model):
    KIND_EXPENSE = 'expense'
    KIND_INCOME = 'income'
    KIND_CHOICES = [
        (KIND_EXPENSE, 'Gider'),
        (KIND_INCOME, 'Gelir'),
    ]

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='money_categories',
    )
    name = models.CharField(max_length=40)
    kind = models.CharField(max_length=10, choices=KIND_CHOICES)
    color = models.CharField(max_length=7, default='#B85C4A')
    icon = models.CharField(max_length=24, default='tag')
    position = models.PositiveSmallIntegerField(default=0)
    is_default = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['kind', 'position', 'name']
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'kind', 'name'],
                name='unique_money_category_per_user_kind',
            ),
        ]
        indexes = [
            models.Index(fields=['user', 'kind', 'position']),
        ]
        verbose_name = 'Para kategorisi'
        verbose_name_plural = 'Para kategorileri'

    def __str__(self):
        return f'{self.user.username} · {self.get_kind_display()} · {self.name}'


class MoneyTransaction(models.Model):
    KIND_EXPENSE = MoneyCategory.KIND_EXPENSE
    KIND_INCOME = MoneyCategory.KIND_INCOME
    KIND_CHOICES = MoneyCategory.KIND_CHOICES

    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='money_transactions',
    )
    kind = models.CharField(max_length=10, choices=KIND_CHOICES)
    amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        validators=[MinValueValidator(0.01)],
    )
    category = models.ForeignKey(
        MoneyCategory,
        on_delete=models.SET_NULL,
        related_name='transactions',
        null=True,
        blank=True,
    )
    date = models.DateField(default=timezone.localdate)
    note = models.CharField(max_length=160, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-date', '-created_at']
        indexes = [
            models.Index(fields=['user', '-date']),
            models.Index(fields=['user', 'kind', '-date']),
        ]
        verbose_name = 'Para hareketi'
        verbose_name_plural = 'Para hareketleri'

    def __str__(self):
        return f'{self.user.username} · {self.get_kind_display()} · {self.amount}'


# ==================== RADYO SİSTEMİ ====================

class RadioProgram(models.Model):
    """
    Radyo programı modeli
    DJ'ler program oluşturabilir ve canlı yayın yapabilir
    """
    dj = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='radio_programs',
        verbose_name='DJ'
    )
    title = models.CharField(max_length=200, verbose_name='Program Başlığı')
    description = models.TextField(blank=True, verbose_name='Açıklama')
    start_time = models.DateTimeField(verbose_name='Başlangıç Zamanı')
    end_time = models.DateTimeField(verbose_name='Bitiş Zamanı')

    # Yayın durumu
    is_live = models.BooleanField(default=False, verbose_name='Canlı Yayında')
    is_finished = models.BooleanField(default=False, verbose_name='Tamamlandı')

    # Agora.io için benzersiz kanal adı
    agora_channel_name = models.CharField(
        max_length=100,
        unique=True,
        blank=True,
        verbose_name='Agora Kanal Adı'
    )

    # İstatistikler
    listener_count = models.PositiveIntegerField(default=0, verbose_name='Dinleyici Sayısı')
    max_listeners = models.PositiveIntegerField(default=0, verbose_name='Max Dinleyici')

    # Timestamps
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='Oluşturulma')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='Güncellenme')

    class Meta:
        ordering = ['-start_time']
        verbose_name = 'Radyo Programı'
        verbose_name_plural = 'Radyo Programları'
        indexes = [
            models.Index(fields=['-start_time']),
            models.Index(fields=['is_live']),
        ]

    def __str__(self):
        return f"{self.title} - DJ: {self.dj.username}"

    def save(self, *args, **kwargs):
        # Agora kanal adı otomatik oluştur
        if not self.agora_channel_name:
            import uuid
            self.agora_channel_name = f"radio_{uuid.uuid4().hex[:12]}"
        super().save(*args, **kwargs)

    def clean(self):
        from django.core.exceptions import ValidationError

        # Bitiş zamanı başlangıçtan önce olamaz
        if self.end_time <= self.start_time:
            raise ValidationError({
                'end_time': 'Bitiş zamanı başlangıç zamanından sonra olmalıdır.'
            })

        # Çakışan program kontrolü
        conflicts = RadioProgram.objects.filter(
            start_time__lt=self.end_time,
            end_time__gt=self.start_time
        ).exclude(pk=self.pk)

        if conflicts.exists():
            conflict = conflicts.first()
            raise ValidationError(
                f'Bu saatlerde başka bir program var: {conflict.title} '
                f'({conflict.dj.username})'
            )

    @property
    def is_upcoming(self):
        """Program henüz başlamadı mı?"""
        return timezone.now() < self.start_time

    @property
    def is_active_time(self):
        """Şu an program saati mi?"""
        now = timezone.now()
        return self.start_time <= now <= self.end_time

    @property
    def status(self):
        """Program durumu"""
        if self.is_finished:
            return 'finished'
        elif self.is_live:
            return 'live'
        elif self.is_active_time:
            return 'ready'  # Saati geldi ama DJ başlatmamış
        elif self.is_upcoming:
            return 'upcoming'
        else:
            return 'past'

    @property
    def duration_minutes(self):
        """Program süresi (dakika)"""
        delta = self.end_time - self.start_time
        return int(delta.total_seconds() / 60)


class RadioChatMessage(models.Model):
    program = models.ForeignKey(
        RadioProgram,
        on_delete=models.CASCADE,
        related_name='chat_messages'
    )
    user = models.ForeignKey(
        User,
        on_delete=models.CASCADE,
        related_name='radio_chat_messages'
    )
    body = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['created_at']
        indexes = [
            models.Index(fields=['program', 'created_at']),
            models.Index(fields=['user', 'created_at']),
        ]

    def __str__(self):
        return f"{self.program.title} - {self.user.username}: {self.body[:24]}"


@receiver(post_save, sender=Answer)
def ensure_answer_revision_on_create(sender, instance, created, **kwargs):
    if not created:
        return
    from .answer_git import ensure_initial_revision

    ensure_initial_revision(instance)


class LoginRateLimitBucket(models.Model):
    # HMAC identities, never raw IPs, usernames or passwords.
    key = models.CharField(max_length=64, primary_key=True)
    attempts = models.PositiveIntegerField(default=0)
    expires_at = models.DateTimeField(db_index=True)

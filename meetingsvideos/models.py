from django.db import models
from django.db.models.functions import Substr
from django.urls import reverse
from pgvector.django import VectorField
from autoslug import AutoSlugField
from datetime import timedelta
import webvtt

from loc_authorities.api import LocEntity, NameEntity, SubjectEntity
import logging

from .diglib import DiglibAPI
from .embeddings import generate_embeddings

logger = logging.getLogger(__name__)


class AlphaManager(models.Manager):
    """Custom manager to include first letter of LCSH heading, for use
    in creating faceted lists"""

    order_field = None

    def with_first_letter(self):
        return self.annotate(first_letter=Substr(self.order_field, 1, 1)).order_by(
            self.order_field
        )


class LCSHManager(AlphaManager):
    """Only return LCSH headings when used as subjects"""

    order_field = "heading"

    def only_topics(self):
        return self.filter(video__isnull=False).distinct()

    def only_topics_with_first_letter(self):
        first_queryset = self.with_first_letter()
        return first_queryset.filter(video__isnull=False).distinct()


class SpeakerManager(AlphaManager):
    order_field = "lcsh__heading"


class VideoManager(models.Manager):
    def exclude_inductions(self):
        """Do not return member inductions in queryset"""
        return self.exclude(admin_category="INDUCTION")


class LCSH(models.Model):
    heading = models.CharField(max_length=200)
    uri = models.CharField(max_length=200, blank=True, null=True, unique=True)
    slug = AutoSlugField(populate_from="heading", unique=True)

    CATEGORY_CHOICES = {
        "PERSONAL_NAME": "Personal name",
        "CORPORATE_NAME": "Corporate name",
        "GEOGRAPHIC": "Geographic",
        "TOPIC": "Topic",
        "COMPLEX_SUBJECT": "Complex subject",
        "GENRE_FORM": "Genre/Form",
        "TITLE": "Title",
        "OTHER": "Other",
    }

    category = models.CharField(choices=CATEGORY_CHOICES, max_length=50)

    AUTHORITY_CHOICES = {
        "LOC": "LOC",
        "VIAF": "VIAF",
        "ORCID": "ORCID",
        "LOCAL": "Local",
        "OTHER": "Other",
    }

    authority = models.CharField(choices=AUTHORITY_CHOICES, max_length=50)

    components = models.ManyToManyField(
        "self", blank=True, symmetrical=False, related_name="component_of"
    )

    objects = LCSHManager()

    class Meta:
        verbose_name = "LCSH"
        verbose_name_plural = "LCSH"
        ordering = ["heading"]

    def __str__(self):
        return self.heading

    def without_dates(self):
        pass

    def save(self, **kwargs):
        # setting category as proxy for create vs update
        # make LOC subjects require lookup - change?
        if self.authority == "LOC" and not self.category:
            self.set_loc_data()
        super().save(**kwargs)
        # set components after save to avoid calling save method twice
        if self.category == "COMPLEX_SUBJECT" and not self.components.exists():
            self.get_components()

    @property
    def loc(self):
        uri = self.uri
        if uri.startswith("n"):
            entity = NameEntity(uri)
        elif uri.startswith("sh"):
            entity = SubjectEntity(uri)
        else:
            entity = LocEntity(uri)
        return entity

    def set_loc_data(self):
        category_mapping = {
            "http://www.loc.gov/mads/rdf/v1#PersonalName": "PERSONAL_NAME",
            "http://www.loc.gov/mads/rdf/v1#CorporateName": "CORPORATE_NAME",
            "http://www.loc.gov/mads/rdf/v1#Geographic": "GEOGRAPHIC",
            "http://www.loc.gov/mads/rdf/v1#Topic": "TOPIC",
            "http://www.loc.gov/mads/rdf/v1#ComplexSubject": "COMPLEX_SUBJECT",
            "http://www.loc.gov/mads/rdf/v1#Title": "TITLE",
            "http://www.loc.gov/mads/rdf/v1#GenreForm": "GENRE_FORM",
        }
        loc_entity = self.loc
        self.heading = str(loc_entity.authoritative_label)
        instances = [str(i) for i in loc_entity.instance_of]
        try:
            category = list(set(category_mapping.keys()).intersection(instances))[0]
            self.category = category_mapping[category]
        except IndexError:
            self.category = "OTHER"
            logger.warning(
                f"No matching instance found while setting LoC data for {self.uri}."
            )

    def get_components(self):
        loc_entity = self.loc
        for c in loc_entity.components:
            if isinstance(c, NameEntity) or isinstance(c, SubjectEntity):
                uri_stub = c.uri.split("/")[-1]
                component, _ = LCSH.objects.get_or_create(uri=uri_stub, authority="LOC")
                self.components.add(component)


class AcademicDiscipline(models.Model):
    name = models.CharField(max_length=100)
    slug = AutoSlugField(populate_from="name", unique=True)

    def __str__(self):
        return self.name


class APSDepartment(models.Model):
    name = models.CharField(max_length=50)
    slug = AutoSlugField(populate_from="name", unique=True)

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = "APS department"


class Speaker(models.Model):
    display_name = models.CharField(
        max_length=200,
        help_text="The name as it would appear on a program, in order with no dates, e.g. 'Joyce Carol Oates'",
    )
    # prevent deletion of LCSH if still associated with a speaker
    lcsh = models.OneToOneField(LCSH, on_delete=models.PROTECT)
    objects = SpeakerManager()
    # TODO: is this redundant with LCSH?
    label = models.CharField(max_length=200)
    slug = AutoSlugField(populate_from="display_name", unique=True)

    # @property
    # def label(self):
    #     return self.lcsh.heading

    def __str__(self):
        # return self.label
        return self.lcsh.heading

    def save(self, **kwargs):
        self.display_name = self.display_name.strip()
        self.label = self.lcsh.heading
        super().save(**kwargs)

    def get_absolute_url(self):
        return reverse("speaker_detail", kwargs={"slug": self.slug})

    # TODO: if we want to keep using this, refactor to still work now that an affiliation can be associated with multiple meetings
    # def get_most_recent_affiliation(self):
    #     if len(self.affiliation_set.all()) > 0:
    #         return self.affiliation_set.all().order_by("-meeting")[0]
    #     else:
    #         return ""

    class Meta:
        # ordering = ["label"]
        ordering = ["lcsh__heading"]


class Affiliation(models.Model):
    speaker = models.ForeignKey(Speaker, on_delete=models.CASCADE)
    meetings = models.ManyToManyField("Meeting", blank=True)
    position = models.CharField(max_length=255, blank=True)
    institution = models.CharField(max_length=255, blank=True)

    def __str__(self):
        if self.position and self.institution:
            affiliation_str = f"{self.position}\n{self.institution}"
        else:
            affiliation_str = f"{self.position}{self.institution}"
        return affiliation_str


class WithNotes(models.Model):
    """
    Includes display_notes field (for additional text to display on the page
    for a given Meeting, Video, etc.) and admin_notes field (for information
    attached to a record that should NOT be displayed publicly)"""

    display_notes = models.TextField(
        blank=True, help_text="Additional text to display publicly"
    )
    admin_notes = models.TextField(
        blank=True,
        help_text="Use to attach additional information to record that will NOT display publicly",
    )

    class Meta:
        abstract = True


class Meeting(WithNotes):
    display_date = models.CharField(
        max_length=20,
        help_text="Human-readable date, e.g. 'November 2023' or 'April 2025",
    )
    start_date = models.DateField("First day of meeting - month, day, and year")
    end_date = models.DateField("Last day of meeting - month, day, and year")
    url = models.URLField(
        help_text="If this meeting has a page on the APS website, link it here",
        blank=True,
    )
    program_node = models.IntegerField(blank=True, null=True, unique=True)
    manifest = models.URLField(blank=True, null=True)
    slug = AutoSlugField(populate_from="display_date", unique=True)

    def videos_by_time(self):
        return self.video_set.all().order_by("date", "order_in_day")

    def videos_by_date(self, query_date):
        return self.video_set.filter(date=query_date).order_by("order_in_day")

    def get_program_url(self):
        return f"https://diglib.amphilsoc.org/node/{self.program_node}"

    def generate_manifest(self):
        """Generate a manifest. This does not save, so you must separately call save"""
        if not self.manifest:
            diglib = DiglibAPI()
            iiif_data = diglib.generate_and_save_iiif_manifest(self.program_node)
            manifest_path = iiif_data["@id"] + "/manifest.json"
            self.manifest = manifest_path
        

    def random_video_choices(self):
        # note this is not performant but fine for current database size
        return self.video_set.order_by("?")[:3]

    def __str__(self):
        return self.display_date

    class Meta:
        ordering = ["-start_date"]


class ProgramInfo(WithNotes):
    title = models.CharField(max_length=200)
    meeting = models.ForeignKey(Meeting, on_delete=models.CASCADE)
    slug = AutoSlugField(populate_from="title", unique=True)

    def __str__(self):
        return self.title

    def save(self, **kwargs):
        self.title = self.title.strip()
        super().save(**kwargs)

    class Meta:
        abstract = True


class Symposium(ProgramInfo):
    moderators = models.ManyToManyField(Speaker, blank=True)
    date = models.DateField()

    def videos_by_time(self):
        return self.video_set.all().order_by("date", "order_in_day")

    class Meta:
        verbose_name_plural = "Symposia"
        ordering = ["-date"]


class Subtitle(models.Model):
    start = models.DurationField()
    end = models.DurationField()
    text = models.TextField()
    video = models.ForeignKey("Video", on_delete=models.CASCADE)

    def __str__(self):
        return self.text[:50]

    class Meta:
        ordering = ["start"]


class Embedding(models.Model):
    video = models.ForeignKey("Video", on_delete=models.CASCADE)
    vector = VectorField(dimensions=384)


class Video(ProgramInfo):
    lecture_additional_info = models.CharField(
        blank=True,
        help_text="e.g. '__ Memorial Lecture' or 'Keynote Lecture'",
        max_length=255,
    )
    symposium = models.ForeignKey(
        Symposium, blank=True, null=True, on_delete=models.SET_NULL
    )
    date = models.DateField("Month, day, and year.")
    order_in_day = models.IntegerField(default=0)
    speakers = models.ManyToManyField(Speaker, blank=True)
    abstract = models.TextField(blank=True)
    lcsh = models.ManyToManyField(LCSH, blank=True)
    # TODO: add validation for this
    doi = models.CharField(blank=True, max_length=255)
    proceedings_title = models.CharField(blank=True, max_length=255)
    node = models.IntegerField(blank=True, null=True, unique=True)
    service_file = models.URLField(blank=True, null=True)
    youtube_url = models.URLField(blank=True, null=True)
    vtt_file = models.FileField(blank=True, null=True, upload_to="transcripts/")

    ADMIN_CATEGORY_CHOICES = {
        "ARCHIVES": "APS Archives",
        "INDUCTION": "Member Induction",
        "AWARDS": "Presentation of Awards",
        "CONCERT": "Concert",
        "LECTURE": "Lecture",
        "CONVERSATION": "In Conversation",
        "PANEL": "Panel Discussion",
        "OTHER": "Other",
    }

    admin_category = models.CharField(choices=ADMIN_CATEGORY_CHOICES, max_length=50)

    aps_departments = models.ManyToManyField(APSDepartment, blank=True)

    # add: default=Other
    academic_disciplines = models.ManyToManyField(AcademicDiscipline)

    objects = VideoManager()

    def get_absolute_url(self):
        return reverse("video_detail", kwargs={"slug": self.slug})

    def first_in_symposium(self):
        # videos = Symposium.objects.get(pk=self.symposium.pk)
        # videos = Video.objects.filter(symposium=self.symposium).order_by('time')
        if self.symposium:
            if self.symposium.videos_by_time()[0] == self:
                return True
        else:
            return False

    def get_prev(self):
        if self.symposium:
            videos = list(self.symposium.videos_by_time())
            i = videos.index(self)
            if i > 0:
                return videos[i - 1]
        else:
            return None

    def get_next(self):
        if self.symposium:
            videos = list(self.symposium.videos_by_time())
            i = videos.index(self)

            if i < len(videos) - 1:
                return videos[i + 1]
        else:
            return None

    def get_diglib_url(self):
        return f"https://diglib.amphilsoc.org/node/{self.node}"

    def create_subtitles(self):
        """Automatically create items of class Subtitle from webvtt transcript"""
        with self.vtt_file.open('r') as f:
            vtt = webvtt.from_buffer(f)

        for caption in vtt:
            sub = Subtitle(
                start=timedelta(milliseconds=caption.start_in_milliseconds),
                end=timedelta(milliseconds=caption.end_in_milliseconds),
                text=caption.text,
                video=self
            )
            sub.save()

    def create_video_embeddings(self):
        """Generate vector embeddings from the text in the VTT file"""
        with self.vtt_file.open('r') as f:
            vtt = webvtt.from_buffer(f)

        text = [caption.text for caption in vtt]
        text = ' '.join(text)
        embeddings = generate_embeddings(text)
        for e in embeddings:
            vec = Embedding(
                video=self,
                vector=e
            )
            vec.save()

    class Meta:
        # ordering = ["title"]
        ordering = ["-date", "-order_in_day"]

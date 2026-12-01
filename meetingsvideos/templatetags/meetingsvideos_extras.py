from django import template

register = template.Library()


@register.simple_tag(takes_context=True)
def get_affiliation(context):
    speaker = context["speaker"]
    video = context["video"]
    meeting = video.meeting
    affiliation = speaker.get_affiliation(meeting.pk)
    if affiliation:
        return affiliation.text.replace("\n", "<br>")
    else:
        return None
    # return speaker.get_affiliation(meeting.pk)


@register.filter
def pagination_offset(value):
    if int(value) == 1:
        return 0
    else:
        return int(value) * 10


@register.filter
def filter_affiliations(value, meeting):
    return value.filter(meetings=meeting)


@register.simple_tag(takes_context=True)
def add_qsetarg(context, name, value):
    """Inspired by Simon Willison's blog faceting"""
    query_dict = context["request"].GET.copy()
    if value not in query_dict.getlist(name):
        query_dict.appendlist(name, value)
    return "?" + query_dict.urlencode()


@register.simple_tag(takes_context=True)
def remove_qsetarg(context, name, value):
    """Inspired by Simon Willison's blog faceting"""
    query_dict = context["request"].GET.copy()
    query_dict.setlist(name, [v for v in query_dict.getlist(name) if v != value])
    return "?" + query_dict.urlencode()


@register.filter
def format_timestamp(td):
    total_seconds = int(td.total_seconds())
    hours = total_seconds // 3600
    minutes = (total_seconds % 3600) // 60
    seconds = (total_seconds % 3600) % 60

    if hours:
        return f'{hours}:{str(minutes).zfill(2)}:{str(seconds).zfill(2)}'
    else:
        return f'{minutes}:{str(seconds).zfill(2)}'


@register.filter
def get_seconds(td):
    return int(td.total_seconds())

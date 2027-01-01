"""The Arabic words after the numbers of a countdown."""

import pytest

from app.features.custom_commands.counting import count, fill, time_parts

ROW = "{days} يوم و{hours} ساعة و{minutes} دقيقة و{seconds} ثانية"


@pytest.mark.parametrize("number, days, hours, minutes, seconds", [
    (0, "0 يوم", "0 ساعة", "0 دقيقة", "0 ثانية"),
    (1, "يوم", "ساعة", "دقيقة", "ثانية"),
    (2, "يومان", "ساعتان", "دقيقتان", "ثانيتان"),
    (3, "3 أيام", "3 ساعات", "3 دقائق", "3 ثوانٍ"),
    (10, "10 أيام", "10 ساعات", "10 دقائق", "10 ثوانٍ"),
    (11, "11 يوم", "11 ساعة", "11 دقيقة", "11 ثانية"),
    (59, "59 يوم", "59 ساعة", "59 دقيقة", "59 ثانية"),
    (100, "100 يوم", "100 ساعة", "100 دقيقة", "100 ثانية"),
    (105, "105 أيام", "105 ساعات", "105 دقائق", "105 ثوانٍ"),
    (365, "365 يوم", "365 ساعة", "365 دقيقة", "365 ثانية"),
])
def test_every_number_has_its_word(number, days, hours, minutes, seconds):
    assert [count(number, unit) for unit in range(4)] == [days, hours, minutes, seconds]


@pytest.mark.parametrize("seconds, text", [
    (5 * 86400 + 3 * 3600 + 10 * 60 + 11, "5 أيام و3 ساعات و10 دقائق و11 ثانية"),
    (13 * 86400 + 3600 + 120, "13 يوم وساعة ودقيقتان"),  # no "and 0 seconds"
    (3600 + 53, "ساعة و53 ثانية"),
    (86400 + 7 * 60, "يوم و7 دقائق"),
    (86399, "23 ساعة و59 دقيقة و59 ثانية"),  # less than a day: nothing about days
    (0, "0 ثانية"),
])
def test_a_row_leaves_out_what_is_zero(seconds, text):
    assert fill(ROW, time_parts(seconds)) == text


@pytest.mark.parametrize("template, text", [
    ("{days} أيام، و {hours} ساعات", "5 أيام، و ساعتان"),  # whatever word was written
    ("{days} ايام {hours} ساعه", "5 أيام 2 ساعه"),  # an unknown word stays
    ("الأيام: {days} يوم | الثواني: {seconds} ثانية", "الأيام: 5 أيام | الثواني: 0 ثانية"),  # not one row
    ("{days} يومي", "5 يومي"),
    ("{nope} يوم و{days} يوم", "{nope} يوم و5 أيام"),
    ("{word} يوم {hours} ساعة", "Eid يوم ساعتان"),  # a name is not a number
    ("{total} يوم و{days} يوم", "{total} يوم و5 يوم"),  # not known at this moment
    ("{title}: {days}d {nope} يوم { } {0}", "Trip {days} يوم: 5d {nope} يوم { } {0}"),
])
def test_the_owners_own_texts(template, text):
    assert fill(template, {"days": 5, "hours": 2, "seconds": 0, "title": "Trip {days} يوم", "word": "Eid"}) == text

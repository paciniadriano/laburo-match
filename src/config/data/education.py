"""The ladder of degrees, lowest first.

Matching ranks a study on it to meet a degree requirement, and the profile review asks how a
study ended only when the study is on it. A course is not: it never satisfies a degree
requirement, so whether it was finished changes nothing and is never asked.
"""

EDUCATION_ORDER = ("secondary", "technical", "bachelor", "master", "doctorate")

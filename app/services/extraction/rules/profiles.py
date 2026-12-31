"""Layout families. A profile only adds labels and sections to the shared rules.

The KSeF visualisation gets its own profile when there are files to test it on.
"""

from collections.abc import Callable
from dataclasses import dataclass

from app.services.extraction.pdf_layout import PdfLayout
from app.services.extraction.rules.labels import Labels


@dataclass(frozen=True)
class Profile:
    name: str
    labels: Labels
    matches: Callable[[PdfLayout], bool]


GENERIC = Profile("generic", Labels(), lambda _: True)
# The first matching profile wins, so the generic one stays last.
PROFILES = (GENERIC,)


def select_profile(layout: PdfLayout) -> Profile:
    return next(profile for profile in PROFILES if profile.matches(layout))

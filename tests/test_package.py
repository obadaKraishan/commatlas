import re

import commatlas


def test_version_is_semver():
    assert re.fullmatch(r"\d+\.\d+\.\d+", commatlas.__version__)

"""A folded skill's description says what it is now: one skill for every stack.

`shipping-work` (#537) and `reviewing-code` (#536) were each the baseline of a
variant family, and their descriptions said so: "the fallback of last resort …
for any stack with no dedicated … variant" (#240). Release 2 of each fold
deleted the variants, so that clause told the selection surface two false
things: that a better match exists for a FastAPI, Click or PHP repo, and that
this skill is for whatever is left over. A model reading it could pass over the
only skill there is.

A baseline that has variants must make the claim, which
`test_variant_families.py` holds.

No API calls. Whether the description routes is for the billed
`test_trigger_routing.py` and `test_competitive_selection.py`.
"""

import pytest

from tests.utils.skill_families import FOLDED_SKILLS
from tests.utils.skill_loader import SKILLS_DIR, load_skill


@pytest.fixture(params=FOLDED_SKILLS)
def folded(request) -> tuple[str, str]:
    return request.param, load_skill(SKILLS_DIR / request.param).description


def test_it_claims_no_fallback_role(folded):
    name, description = folded
    for marker in ("last resort", "no dedicated", "fallback"):
        assert marker not in description.lower(), (
            f"{name}'s description still claims a fallback role ({marker!r}); "
            f"there is no variant for it to fall back from:\n  {description!r}"
        )


def test_it_names_no_variant(folded):
    name, description = folded
    assert f"{name}-" not in description, (
        f"{name}'s description names a variant family that no longer exists:\n"
        f"  {description!r}"
    )


def test_it_says_it_detects_the_stack(folded):
    name, description = folded
    lowered = description.lower()
    assert "one skill for every stack" in lowered and "detects" in lowered, description
    for stack in ("fastapi", "click", "php"):
        assert stack in lowered, (
            f"{name}'s description should name the stacks it detects, so a model "
            f"choosing for a {stack} repo sees it is covered; missing {stack!r}:"
            f"\n  {description!r}"
        )

"""A judge's answer about one job."""

from pydantic import BaseModel, Field


# Claude is sent this schema, which would include a docstring.
class Verdict(BaseModel):
    match: bool
    score: int = Field(ge=0, le=100)
    reason: str

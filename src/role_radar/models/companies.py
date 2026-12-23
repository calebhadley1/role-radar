"""The companies to follow."""

from typing import Annotated, Self

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

BoardName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class Companies(BaseModel):
    """The boards to follow, with one field for each entry in SOURCES."""

    model_config = ConfigDict(extra="forbid")

    ashby: list[BoardName] = []
    greenhouse: list[BoardName] = []

    @model_validator(mode="after")
    def lists_a_company(self) -> Self:
        if not self.boards():
            raise ValueError("lists no companies")
        return self

    def boards(self) -> list[tuple[str, str]]:
        """Every board to fetch, as (source, board) pairs."""
        return [(source, board) for source, boards in self for board in boards]

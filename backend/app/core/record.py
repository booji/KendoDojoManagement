"""The base of every record a repository hands back."""

from pydantic import BaseModel, ConfigDict


class Record(BaseModel):
    """Plain values read from the database, frozen.

    A validation error names the field that failed but not its value, which may
    be a secret or personal data. Mark a field that holds a secret
    ``Field(repr=False)``, so that printing the record leaves it out.
    """

    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)

"""Reading and validating YAML config files."""

from pathlib import Path

from pydantic import BaseModel
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError


def load_config[Model: BaseModel](path: Path, model: type[Model]) -> Model:
    """Read a YAML file into `model`. Raises ValueError naming the file if it is not valid.

    A repeated key is an error, so a second block cannot silently replace the first.
    """
    try:
        values = YAML(typ="safe").load(path.read_text(encoding="utf-8"))
    except YAMLError as error:
        raise ValueError(f"{path}: invalid YAML: {error}") from error
    try:
        # An empty file sets nothing, which is up to the model to accept or reject.
        return model.model_validate({} if values is None else values)
    except ValueError as error:
        raise ValueError(f"{path}: {error}") from error

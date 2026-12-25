# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.


import os
from typing import Any, cast

from pydantic import ConfigDict, Field

from supervaizer.common import SvBaseModel, log


class ParameterAbstract(SvBaseModel):
    """
    Base model for agent parameters that defines configuration and metadata.

    Parameters can be environment variables, secrets, or regular configuration values
    that are used by agents during execution. The Supervaize platform uses this
    model to manage parameter definitions and values.
    """

    name: str = Field(
        description="The name of the parameter, as used in the agent code"
    )
    description: str | None = Field(
        default=None,
        description="The description of the parameter, used in the Supervaize UI",
    )
    is_environment: bool = Field(
        default=False,
        description="Whether the parameter is set as an environment variable",
    )
    value: str | None = Field(
        default=None,
        description="The value of the parameter - provided by the Supervaize platform",
        repr=False,  # it can be a secret
    )
    is_secret: bool = Field(
        default=False,
        description="Whether the parameter is a secret - hidden from the user in the Supervaize UI",
    )
    is_required: bool = Field(
        default=False,
        description="Whether the parameter is required, used in the Supervaize UI",
    )

    model_config = cast(
        ConfigDict,
        {
            "reference_group": "Core",
            "example_dict": {
                "name": "OPEN_API_KEY",
                "description": "OpenAPI Key",
                "is_environment": True,
                "is_secret": True,
                "is_required": True,
            },
        },
    )


class Parameter(ParameterAbstract):
    @property
    def to_dict(self) -> dict[str, Any]:
        data = super().to_dict
        if self.is_secret:
            data["value"] = "********"
        return data

    @property
    def registration_info(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "is_environment": self.is_environment,
            "is_secret": self.is_secret,
            "is_required": self.is_required,
        }

    def set_value(self, value: str) -> None:
        """Set the value. ``os.environ`` changes only through this method."""
        self.value = value
        if self.is_environment:
            os.environ[self.name] = value


class ParametersSetup(SvBaseModel):
    """
    ParametersSetup model for the Supervaize Control API.

    This represents a collection of parameters that can be used by an agent.
    It contains a dictionary of parameters, where the key is the parameter name
    and the value is the parameter object.

    Example:
    ```python
    ParametersSetup.from_list([
        Parameter(name="parameter1", value="value1"),
        Parameter(name="parameter2", value="value2", description="desc2"),
    ])
    ```
    """

    definitions: dict[str, Parameter] = Field(
        description="A dictionary of Parameters, where the key is the parameter name and the value is the parameter object.",
    )

    model_config = cast(ConfigDict, {"reference_group": "Core"})

    @classmethod
    def from_list(
        cls, parameter_list: list[Parameter | dict[str, Any]] | None
    ) -> "ParametersSetup | None":
        if not parameter_list:
            return None

        if parameter_list and isinstance(
            parameter_list[0], dict
        ):  # TODO: add test for this
            parameter_list_casted = [
                Parameter(**parameter)
                for parameter in parameter_list
                if isinstance(parameter, dict)
            ]
            parameter_list = parameter_list_casted  # type: ignore
        return cls(
            definitions={parameter.name: parameter for parameter in parameter_list}  # type: ignore
        )

    def value(self, name: str) -> str | None:
        parameter = self.definitions.get(name, None)
        return parameter.value if parameter else None

    @property
    def registration_info(self) -> list[dict[str, Any]]:
        return [parameter.registration_info for parameter in self.definitions.values()]

    def update_values_from_server(
        self, server_parameters_setup: list[dict[str, Any]]
    ) -> "ParametersSetup":
        """Set the values from the server. Raises ValueError for an unknown name."""
        for parameter in server_parameters_setup:
            if parameter.get("name", None) in self.definitions:
                def_parameter = self.definitions[parameter["name"]]
                def_parameter.set_value(parameter["value"])
            else:
                # The name only: the value can be a secret.
                name = parameter.get("name")
                message = f"Parameter {name!r} not found in definitions"
                log.error(message)
                raise ValueError(message)

        return self

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        """Validate parameter names and values.

        ``invalid_parameters`` maps a parameter name to its error message;
        ``errors`` lists the same messages.
        """
        invalid: dict[str, str] = {}
        if not isinstance(parameters, dict):
            invalid["parameters"] = (
                f"Parameters must be a dictionary, got {type(parameters).__name__}"
            )
        else:
            # A None value counts as missing.
            for name, definition in self.definitions.items():
                if definition.is_required and parameters.get(name) is None:
                    invalid[name] = f"Required parameter '{name}' is missing"
            for name, value in parameters.items():
                if name not in self.definitions:
                    invalid[name] = f"Unknown parameter '{name}'"
                elif value is not None and not isinstance(value, str):
                    invalid[name] = (
                        f"Parameter '{name}' must be a string, got {type(value).__name__}"
                    )
        return {
            "valid": not invalid,
            "errors": list(invalid.values()),
            "invalid_parameters": invalid,
        }

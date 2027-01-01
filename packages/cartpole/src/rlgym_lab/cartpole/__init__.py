"""The CartPole adapter: the codec for the state of ``rlgym-cartpole``."""

from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field
from rlgym.cartpole.api import Cart, CartPoleConfig, CartPoleState, Pole
from rlgym_lab.core.codec import StateCodec


def _unit(name: str) -> dict[str, Any]:
    return {"x-unit": name}


Finite = Annotated[float, Field(allow_inf_nan=False)]
Positive = Annotated[float, Field(gt=0, allow_inf_nan=False)]
Limit = Annotated[float, Field(gt=0)]  # may be infinite: the episode then never ends because of it


class _Model(BaseModel):
    model_config = ConfigDict(strict=True)


class ConfigModel(_Model):
    """When the episode ends."""

    x_threshold: Limit = Field(description="Largest distance from the center", json_schema_extra=_unit("m"))
    theta_threshold: Limit = Field(description="Largest angle of the pole", json_schema_extra=_unit("rad"))


class PoleModel(_Model):
    """The pole. Its angle is 0 when it stands straight, and positive when it leans to the right."""

    mass: Positive = Field(json_schema_extra=_unit("kg"))
    length: Positive = Field(description="Half of the pole's length", json_schema_extra=_unit("m"))
    theta: Finite = Field(description="Angle", json_schema_extra=_unit("rad"))
    theta_dot: Finite = Field(description="Angular velocity", json_schema_extra=_unit("rad/s"))


class CartModel(_Model):
    """The cart. Its position is 0 at the center."""

    mass: Positive = Field(json_schema_extra=_unit("kg"))
    x: Finite = Field(description="Position", json_schema_extra=_unit("m"))
    x_dot: Finite = Field(description="Velocity", json_schema_extra=_unit("m/s"))


class CartPoleModel(_Model):
    """What a ``CartPoleState`` contains.

    The position and the angle may be past their limits: they are at the last step of an episode.
    """

    config: ConfigModel
    pole: PoleModel
    cart: CartModel


class CartPoleCodec(StateCodec[CartPoleState, CartPoleModel]):
    """Turns a ``CartPoleState`` into plain data and back."""

    id = "cartpole/state"
    version = 1
    model = CartPoleModel

    def encode(self, state: CartPoleState) -> CartPoleModel:
        """Describe a state.

        It doesn't check the values, so that a state the user's own components made wrong can still
        be seen. ``float`` also turns numpy numbers into Python ones.

        :param state: the state.
        :type state: CartPoleState
        :return: its description.
        :rtype: CartPoleModel
        """
        config, pole, cart = state.config, state.pole, state.cart
        return CartPoleModel.model_construct(
            config=ConfigModel.model_construct(
                x_threshold=float(config.x_threshold), theta_threshold=float(config.theta_threshold)
            ),
            pole=PoleModel.model_construct(
                mass=float(pole.mass),
                length=float(pole.length),
                theta=float(pole.theta),
                theta_dot=float(pole.theta_dot),
            ),
            cart=CartModel.model_construct(mass=float(cart.mass), x=float(cart.x), x_dot=float(cart.x_dot)),
        )

    def decode(self, model: CartPoleModel) -> CartPoleState:
        """Build a state.

        :param model: its description.
        :type model: CartPoleModel
        :return: a new state.
        :rtype: CartPoleState
        """
        config, pole, cart = model.config, model.pole, model.cart
        return CartPoleState(
            config=CartPoleConfig(x_threshold=config.x_threshold, theta_threshold=config.theta_threshold),
            pole=Pole(mass=pole.mass, length=pole.length, theta=pole.theta, theta_dot=pole.theta_dot),
            cart=Cart(mass=cart.mass, x=cart.x, x_dot=cart.x_dot),
        )

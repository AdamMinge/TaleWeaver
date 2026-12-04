"""Setting a game's own models in tests (as the admin's SetGameModels does)."""

from typing import Any
from uuid import UUID

from fakes import MemoryStore, memory_uow_factory

GAME_MODELS = ("claude-sonnet-5-5", "claude-opus-5")


async def give_models(
    store: MemoryStore, game_id: UUID, models: tuple[str, str] = GAME_MODELS
) -> Any:
    async with memory_uow_factory(store)() as uow:
        game = await uow.games.get(game_id)
        assert game is not None
        options = game.options.model_copy(
            update={"main_model": models[0], "cheap_model": models[1]}
        )
        await uow.games.set_options(game_id, options)
        await uow.commit()
    return options

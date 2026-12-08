"""Making pictures: the job builds the prompt from the pack's latest style and the subject's
words, calls the generator, and keeps the picture under its key."""

from datetime import timedelta
from uuid import UUID

from builders import T0
from picture_helpers import ART, Rig, picture_world, styled_pack, with_wolf_description
from taleweaver_engine.packs.art import ArtStyle
from taleweaver_server.application.packs import PublishPackVersion
from taleweaver_server.application.pictures.making import queue_picture
from taleweaver_server.application.pictures.prompt import seed_for, style_hash
from taleweaver_server.domain.errors import ImageFailedError, ImagesUnavailableError
from taleweaver_server.domain.pictures import PictureKey
from taleweaver_server.domain.world import Entity, EntityKind

GRIM = ArtStyle(style="grim oil", avoid="text, blur", framing={"item": "{subject} on cloth"})
WOLF = PictureKey(scope="pack", owner="base", kind="creature", subject="wolf")


async def queue(rig: Rig, key: PictureKey, **kw: object) -> None:
    async with rig.factory() as uow:
        await queue_picture(uow, key, now=rig.clock(), **kw)  # type: ignore[arg-type]
        await uow.commit()


def stored(rig: Rig, key: PictureKey) -> tuple[object, bytes] | None:
    return rig.store.data.pictures.get(key.text)


def game_key(game_id: UUID, kind: str, subject: str) -> PictureKey:
    return PictureKey.of("game", str(game_id), kind, subject)


async def test_make_picture_stores_webp_with_style_hash_and_seed() -> None:
    rig = Rig()
    _, game_id = await picture_world(rig.factory)
    await queue(rig, WOLF, game_hint=game_id)
    assert await rig.run_all() == 1
    async with rig.factory() as uow:
        data = await uow.pictures.get(WOLF.text)
    assert data is not None
    picture, image = data
    assert (picture.pack_id, picture.game_id, picture.kind, picture.subject_id) == (
        "base",
        None,
        "creature",
        "wolf",
    )
    assert picture.prompt == "full-body view of Wolf, in its natural surroundings, grim oil"
    assert picture.negative == "text, blur, nudity, nsfw, sexual content, explicit gore"
    assert picture.seed == seed_for(WOLF.text, 0) and picture.remakes == 0
    assert picture.style_hash == style_hash(GRIM, "creature")
    assert picture.checkpoint == rig.images.checkpoint
    assert (picture.width, picture.height) == (832, 1216)
    assert image == rig.images.made[-1][1]


async def test_unreachable_generator_postpones_without_an_attempt() -> None:
    rig = Rig()
    await picture_world(rig.factory)
    rig.images.fail = ImagesUnavailableError("connection refused")
    await queue(rig, WOLF)
    assert await rig.runner.execute() is True
    (job,) = rig.store.data.jobs.values()
    assert (job.status, job.attempts) == ("queued", 0)
    assert job.run_after == T0 + rig_minutes(10)
    assert rig.pause.until == T0 + rig_minutes(10)
    assert await rig.runner.execute() is False  # paused: nothing is tried meanwhile
    rig.images.fail = None
    rig.later(10)
    assert await rig.runner.execute() is True
    assert WOLF.text in rig.store.data.pictures


async def test_generator_error_retries_then_gives_up() -> None:
    rig = Rig()
    await picture_world(rig.factory)
    rig.images.fail = ImageFailedError("node errors")
    await queue(rig, WOLF)
    for _ in range(3):
        rig.later(60)
        await rig.runner.execute()
    (job,) = rig.store.data.jobs.values()
    assert job.status == "failed" and job.last_error == "ImageFailedError"
    assert WOLF.text not in rig.store.data.pictures


async def test_secret_entity_is_never_made() -> None:
    rig = Rig()
    _, game_id = await picture_world(rig.factory)
    async with rig.factory() as uow:
        await uow.entities.put(
            Entity(
                game_id=game_id,
                id="masked-man",
                kind=EntityKind.PERSON,
                name="The Masked Man",
                summary="Secretly the baron.",
                secret=True,
                created_turn=1,
                updated_turn=1,
            )
        )
        await uow.commit()
    await queue(rig, game_key(game_id, "entity", "masked-man"))
    assert await rig.run_all() == 1
    assert rig.images.made == [] and rig.store.data.pictures == {}


async def test_a_summary_that_names_a_secret_stays_out_of_the_prompt() -> None:
    rig = Rig()
    _, game_id = await picture_world(rig.factory)

    def person(id: str, name: str, summary: str, *, secret: bool) -> Entity:
        return Entity(
            game_id=game_id,
            id=id,
            kind=EntityKind.PERSON if id != "red-hand" else EntityKind.FACTION,
            name=name,
            summary=summary,
            secret=secret,
            created_turn=1,
            updated_turn=1,
        )

    async with rig.factory() as uow:
        await uow.entities.put(person("red-hand", "The Red Hand", "A cult.", secret=True))
        await uow.entities.put(
            person("hob", "Mayor Hob", "A front for the Red Hand cult.", secret=False)
        )
        await uow.commit()
    await queue(rig, game_key(game_id, "entity", "hob"))
    await rig.run_all()
    ((request, _),) = rig.images.made
    assert "Mayor Hob" in request.prompt and "Red Hand" not in request.prompt


async def test_a_place_is_framed_as_a_place() -> None:
    rig = Rig()
    _, game_id = await picture_world(rig.factory)
    async with rig.factory() as uow:
        await uow.entities.put(
            Entity(
                game_id=game_id,
                id="old-mill",
                kind=EntityKind.PLACE,
                name="The Old Mill",
                summary="A burned mill by the river.",
                created_turn=1,
                updated_turn=1,
            )
        )
        await uow.commit()
    key = game_key(game_id, "entity", "old-mill")
    await queue(rig, key)
    await rig.run_all()
    picture, _ = rig.store.data.pictures[key.text]
    assert picture.prompt.startswith("wide establishing view of The Old Mill, A burned mill")
    assert (picture.game_id, picture.pack_id, picture.width) == (game_id, None, 1216)


async def test_member_prompt_names_archetype_and_gear() -> None:
    rig = Rig()
    _, game_id = await picture_world(rig.factory)
    async with rig.factory() as uow:
        (hero,) = await uow.party.members(game_id)
    key = game_key(game_id, "member", hero.id)
    await queue(rig, key)
    await rig.run_all()
    picture, _ = rig.store.data.pictures[key.text]
    assert "Mira, a Soldier, carrying Sword" in picture.prompt
    assert picture.prompt.startswith("head-and-shoulders portrait of Mira")


async def test_remake_uses_next_seed() -> None:
    rig = Rig()
    await picture_world(rig.factory)
    await queue(rig, WOLF)
    await rig.run_all()
    await queue(rig, WOLF, remake=True)
    await rig.run_all()
    picture, _ = rig.store.data.pictures[WOLF.text]
    assert (picture.remakes, picture.seed) == (1, seed_for(WOLF.text, 1))


async def test_pack_picture_from_a_game_uses_the_games_text_and_the_latest_style() -> None:
    rig = Rig()
    pack = styled_pack(entries=with_wolf_description("A lean grey wolf."))
    _, game_id = await picture_world(rig.factory, pack=pack)
    newer = styled_pack(
        art=ART.replace("grim oil", "bright ink"),
        entries=with_wolf_description("A huge dire beast."),
    )
    await PublishPackVersion(rig.factory, lambda: T0).execute(newer)
    await queue(rig, WOLF, game_hint=game_id)
    await rig.run_all()
    picture, _ = rig.store.data.pictures[WOLF.text]
    assert "A lean grey wolf" in picture.prompt and picture.prompt.endswith("bright ink")


async def test_a_batch_takes_the_latest_text() -> None:
    rig = Rig()
    await picture_world(rig.factory, pack=styled_pack(entries=with_wolf_description("Lean.")))
    newer = styled_pack(entries=with_wolf_description("Huge."))
    await PublishPackVersion(rig.factory, lambda: T0).execute(newer)
    await queue(rig, WOLF, priority=10)
    await rig.run_all()
    picture, _ = rig.store.data.pictures[WOLF.text]
    assert "Wolf, Huge, in" in picture.prompt


async def test_an_unknown_subject_finishes_quietly() -> None:
    rig = Rig()
    await picture_world(rig.factory)
    await queue(rig, PictureKey.of("pack", "base", "creature", "dragon"))
    assert await rig.run_all() == 1
    (job,) = rig.store.data.jobs.values()
    assert job.status == "done" and rig.images.made == []


def rig_minutes(n: int) -> timedelta:
    return timedelta(minutes=n)


async def test_a_second_first_make_keeps_the_picture_there_is() -> None:
    """Two players ask at once: the second job finds the picture made and leaves it."""
    rig = Rig()
    await picture_world(rig.factory)
    await queue(rig, WOLF)
    await rig.run_all()
    before = stored(rig, WOLF)
    await queue(rig, WOLF)  # not a remake
    await publish_new_description(rig)
    await rig.run_all()
    assert len(rig.images.made) == 1 and stored(rig, WOLF) == before


async def publish_new_description(rig: Rig) -> None:
    """New words for the wolf: a second make would draw something else."""
    await PublishPackVersion(rig.factory, lambda: T0).execute(
        styled_pack(entries=with_wolf_description("A white winter wolf."))
    )


async def test_a_game_subject_with_explicit_words_is_never_drawn() -> None:
    rig = Rig()
    _, game_id = await picture_world(rig.factory)
    async with rig.factory() as uow:
        for id, summary in [("dancer", "A NAKED dancer in the tavern."), ("smith", "A smith.")]:
            await uow.entities.put(
                Entity(
                    game_id=game_id,
                    id=id,
                    kind=EntityKind.PERSON,
                    name=id.title(),
                    summary=summary,
                    created_turn=1,
                    updated_turn=1,
                )
            )
        await uow.commit()
    for id in ("dancer", "smith"):
        await queue(rig, game_key(game_id, "entity", id))
    await rig.run_all()
    ((request, _),) = rig.images.made  # only the smith
    assert request.prompt.startswith("head-and-shoulders portrait of Smith, A smith, ")

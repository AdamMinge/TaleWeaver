"""The composition root: every use case built once, with its collaborators."""

import logging
import secrets
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID

import anthropic
import openai
from pydantic import SecretStr

from taleweaver_server.adapters.embeddings.fastembed import FastEmbedder
from taleweaver_server.adapters.images.comfyui import ComfyUI
from taleweaver_server.adapters.llm.anthropic import AnthropicLLM
from taleweaver_server.adapters.llm.local import LocalLLM
from taleweaver_server.adapters.llm.openai import OpenAILLM
from taleweaver_server.adapters.llm.replay import ReplayLLM
from taleweaver_server.adapters.llm.router import RoutedLLM
from taleweaver_server.adapters.sandbox.files import SCENARIOS_DIR, FileScenarios
from taleweaver_server.application.accounts import (
    Authenticate,
    BootstrapAdmin,
    CreateInvite,
    Login,
    LoginThrottle,
    Logout,
    RedeemInvite,
    TokenCodec,
)
from taleweaver_server.application.admin import (
    AuditLog,
    CreateUser,
    Dashboard,
    ListUsers,
    ResetPassword,
    SetDisabled,
    SetLimits,
    UserDetail,
)
from taleweaver_server.application.admin_data import BrowseData
from taleweaver_server.application.admin_games import (
    ArchiveGameAsAdmin,
    DeleteGame,
    ExportGame,
    InspectGame,
    SearchGames,
    SetGameModels,
)
from taleweaver_server.application.admin_jobs import CancelJob, JobsPage, RetryJob
from taleweaver_server.application.admin_users import (
    ChangeRole,
    DeleteUser,
    OpenInvites,
    RevokeInvite,
    SignOutEverywhere,
)
from taleweaver_server.application.brain.access import ModelAccess
from taleweaver_server.application.brain.fight_story import FightStory
from taleweaver_server.application.brain.game_master import GameMaster
from taleweaver_server.application.brain.memory import (
    IDLE_MINUTES,
    MEMORY_WINDOW,
    EmbedDocs,
    MemoryPass,
)
from taleweaver_server.application.brain.recap import PrepareRecap, ShowRecap
from taleweaver_server.application.catalog import ListArchetypes, ListPacks
from taleweaver_server.application.commands import CommandRegistry, default_commands
from taleweaver_server.application.fight import FightService
from taleweaver_server.application.games import (
    ArchiveGame,
    CreateGame,
    ListGames,
    LoadGameWorld,
    OwnedGame,
)
from taleweaver_server.application.gear import GearService
from taleweaver_server.application.jobs import Handler, Pause, RunNextJob
from taleweaver_server.application.levelup import LevelUpService
from taleweaver_server.application.metering import PRICES, CheckSpend, CostReport, MeteredLLM
from taleweaver_server.application.model_choices import ModelChoices
from taleweaver_server.application.model_command import ModelCommand
from taleweaver_server.application.pack_admin import (
    DiscardDraft,
    ExportVersion,
    ListPackVersions,
    PublishDraft,
    SetDefaultPack,
    UploadPack,
)
from taleweaver_server.application.pack_preview import (
    BrowseEntries,
    ResolvedVersions,
    ShowEntry,
    ShowPackOverview,
)
from taleweaver_server.application.pictures.admin import PictureAdmin
from taleweaver_server.application.pictures.making import MakePicture, PictureQueue
from taleweaver_server.application.pictures.showing import ShowPicture
from taleweaver_server.application.pictures.subjects import PictureSubjects
from taleweaver_server.application.play import PlayCommands
from taleweaver_server.application.sandbox import ListScenarios, StartScenario
from taleweaver_server.application.settings import Defaults, LiveSettings
from taleweaver_server.application.settings_admin import (
    SaveDefaultLimits,
    SaveMemory,
    SaveModels,
    SavePrices,
    SettingsView,
)
from taleweaver_server.application.trade import TradeService
from taleweaver_server.config import Settings, available_providers
from taleweaver_server.domain.llm import LLMClient
from taleweaver_server.domain.memory import JobKind
from taleweaver_server.domain.ports import (
    Clock,
    Embedder,
    ImageGenerator,
    PasswordHasher,
    ScenarioSource,
    SeedSource,
    UnitOfWorkFactory,
)

from .bootstrap import utc_now

SEED_BITS = 32
log = logging.getLogger(__name__)


def random_seed() -> int:
    return secrets.randbits(SEED_BITS)


@dataclass(frozen=True)
class OfficeServices:
    """The admin's heavier controls: roles, deleting users, signing out, invites, jobs."""

    change_role: ChangeRole
    delete_user: DeleteUser
    sign_out: SignOutEverywhere
    open_invites: OpenInvites
    revoke_invite: RevokeInvite
    jobs: JobsPage
    retry_job: RetryJob
    cancel_job: CancelJob


def office_services(uow_factory: UnitOfWorkFactory, clock: Clock) -> OfficeServices:
    return OfficeServices(
        change_role=ChangeRole(uow_factory, clock),
        delete_user=DeleteUser(uow_factory, clock),
        sign_out=SignOutEverywhere(uow_factory, clock),
        open_invites=OpenInvites(uow_factory, clock),
        revoke_invite=RevokeInvite(uow_factory, clock),
        jobs=JobsPage(uow_factory),
        retry_job=RetryJob(uow_factory, clock),
        cancel_job=CancelJob(uow_factory, clock),
    )


@dataclass(frozen=True)
class PictureServices:
    """Everything about pictures. `generator` is None when pictures are off."""

    generator: ImageGenerator | None
    subjects: PictureSubjects
    pause: Pause
    show: ShowPicture
    queue: PictureQueue | None  # None when pictures are off
    admin: PictureAdmin

    @property
    def on(self) -> bool:
        return self.generator is not None


@dataclass(frozen=True)
class Services:
    login: Login
    logout: Logout
    authenticate: Authenticate
    create_invite: CreateInvite
    redeem_invite: RedeemInvite
    bootstrap_admin: BootstrapAdmin
    list_packs: ListPacks
    list_archetypes: ListArchetypes
    list_games: ListGames
    create_game: CreateGame
    list_scenarios: ListScenarios
    start_scenario: StartScenario
    archive_game: ArchiveGame
    load_world: LoadGameWorld
    check_spend: CheckSpend
    cost_report: CostReport
    play_commands: PlayCommands
    commands: CommandRegistry
    llm: LLMClient | None  # None: no model configured, the GM is off
    game_master: GameMaster | None  # None when the GM is off
    fights: FightService  # bosses by the tactician and a told aftermath when the GM is on
    sandbox_fights: FightService  # test games: no tactician, a plain aftermath, no model
    trade: TradeService
    gear: GearService
    levelup: LevelUpService
    dashboard: Dashboard
    list_users: ListUsers
    user_detail: UserDetail
    create_user: CreateUser
    set_disabled: SetDisabled
    reset_password: ResetPassword
    set_limits: SetLimits
    audit_log: AuditLog
    office: OfficeServices
    search_games: SearchGames
    inspect_game: InspectGame
    archive_game_admin: ArchiveGameAsAdmin
    delete_game: DeleteGame
    export_game: ExportGame
    owned_game: OwnedGame
    browse_data: BrowseData
    set_game_models: SetGameModels
    upload_pack: UploadPack
    publish_draft: PublishDraft
    discard_draft: DiscardDraft
    export_version: ExportVersion
    pack_versions: ListPackVersions
    browse_entries: BrowseEntries
    pack_overview: ShowPackOverview
    show_entry: ShowEntry
    set_default_pack: SetDefaultPack
    live: LiveSettings
    model_choices: ModelChoices
    settings_view: SettingsView
    save_models: SaveModels
    save_prices: SavePrices
    save_default_limits: SaveDefaultLimits
    save_memory: SaveMemory
    embedder: Embedder | None  # None: memory search is full-text only
    show_recap: ShowRecap
    clock: Clock
    pictures: PictureServices


DEFAULT_MODELS: dict[str, tuple[str, str]] = {  # (main, cheap) per provider
    "anthropic": ("claude-opus-5-5", "claude-haiku-5-5"),
    "openai": ("gpt-6.2-astra", "gpt-6-luna"),
}


def models_for(settings: Settings) -> tuple[str, str]:
    """The main and cheap models: the settings', else the provider's defaults."""
    main, cheap = DEFAULT_MODELS.get(settings.llm_provider, DEFAULT_MODELS["anthropic"])
    return settings.main_model or main, settings.cheap_model or cheap


def defaults_for(settings: Settings) -> Defaults:
    """What the server runs with until an admin overrides it in the panel."""
    return Defaults(
        models=models_for(settings),
        prices=PRICES,
        daily_limit=settings.default_daily_limit_usd,
        monthly_limit=settings.default_monthly_limit_usd,
        memory_window=MEMORY_WINDOW,
        idle_minutes=IDLE_MINUTES,
    )


PROVIDER_ORDER = ("anthropic", "openai", "local")
PROVIDERS = frozenset(PROVIDER_ORDER)


def providers_set(settings: Settings) -> dict[str, bool]:
    """Whether each provider is set up (a key, or the local URL): the panel shows this,
    never a key."""
    found = available_providers(settings)
    return {name: name in found for name in PROVIDER_ORDER}


def _secret(key: SecretStr | None) -> str:
    return key.get_secret_value() if key is not None else ""


def _clients(settings: Settings) -> dict[str, LLMClient]:
    found = available_providers(settings)
    clients: dict[str, LLMClient] = {}
    if "anthropic" in found:
        key = _secret(settings.anthropic_api_key)
        clients["anthropic"] = AnthropicLLM(anthropic.AsyncAnthropic(api_key=key))
    if "openai" in found:
        clients["openai"] = OpenAILLM(openai.AsyncOpenAI(api_key=_secret(settings.openai_api_key)))
    if "local" in found:
        client = openai.AsyncOpenAI(
            base_url=settings.local_url.strip(),
            api_key=_secret(settings.local_api_key) or "local",
            timeout=settings.local_timeout,
            max_retries=0,  # the brain retries; a busy local GPU shouldn't be asked three times
        )
        clients["local"] = LocalLLM(client, reasoning_effort=settings.local_reasoning_effort)
    return clients


def build_llm(settings: Settings) -> LLMClient | None:
    """A client over every provider set up, or None when the GM stays off."""
    if settings.llm_provider == "none":
        log.info("GM disabled: TALEWEAVER_LLM_PROVIDER is none")
        return None
    if settings.llm_provider == "replay":  # tests only: config refuses it in prod
        log.info("GM replays %s", settings.replay_script)
        return ReplayLLM.from_file(settings.replay_script)
    clients = _clients(settings)
    if not clients:
        log.info("GM disabled: no provider is set up (an API key or TALEWEAVER_LOCAL_URL)")
        return None
    if settings.llm_provider not in clients:
        log.info("GM disabled: the default provider %s isn't set up", settings.llm_provider)
        return None
    return RoutedLLM(clients, default=settings.llm_provider)


def local_lister(llm: LLMClient | None) -> Callable[[], Awaitable[list[str]]] | None:
    """How to ask the local server for its models, when there is one."""
    if not isinstance(llm, RoutedLLM):
        return None
    lister = getattr(llm.clients.get("local"), "models", None)
    return lister if callable(lister) else None


def build_embedder(settings: Settings) -> Embedder | None:
    """The configured embedder; it loads its model on first use, not here."""
    if settings.embedder == "none":
        return None
    return FastEmbedder(cache_dir=settings.embed_cache_dir or None)


def build_images(settings: Settings) -> ImageGenerator | None:
    """The configured image generator; None when pictures are off (no images_url)."""
    if not settings.images_url:
        return None
    token = settings.images_token.get_secret_value() if settings.images_token else None
    return ComfyUI(settings.images_url, token, settings.images_checkpoint)


def model_access(
    llm: LLMClient,
    uow_factory: UnitOfWorkFactory,
    clock: Clock,
    live: LiveSettings,
    check_spend: CheckSpend,
) -> ModelAccess:
    """Every model call metered for the player and game it's made for."""

    def llm_for(user_id: UUID, game_id: UUID) -> LLMClient:
        return MeteredLLM(llm, uow_factory, clock, live, user_id=user_id, game_id=game_id)

    return ModelAccess(llm_for, check_spend, live)


def picture_services(
    uow_factory: UnitOfWorkFactory, clock: Clock, images: ImageGenerator | None
) -> PictureServices:
    subjects = PictureSubjects()
    return PictureServices(
        generator=images,
        subjects=subjects,
        pause=Pause(),
        show=ShowPicture(uow_factory, subjects, clock, enabled=images is not None),
        queue=PictureQueue(clock) if images is not None else None,
        admin=PictureAdmin(uow_factory, subjects, clock, images),
    )


def build_services(  # noqa: PLR0913 - the composition root takes the whole configuration
    settings: Settings,
    uow_factory: UnitOfWorkFactory,
    hasher: PasswordHasher,
    *,
    clock: Clock = utc_now,
    seed_source: SeedSource = random_seed,
    llm: LLMClient | None = None,
    embedder: Embedder | None = None,
    scenarios: ScenarioSource | None = None,
    images: ImageGenerator | None = None,
) -> Services:
    scenarios = scenarios or FileScenarios(SCENARIOS_DIR)  # test mode's, shipped with us
    pictures = picture_services(uow_factory, clock, images)
    codec = TokenCodec(settings.token_secret.get_secret_value().encode())
    load_world = LoadGameWorld(uow_factory)
    available = available_providers(settings)
    # the default provider's own models pass even without its key (the GM is just off)
    usable = available | ({settings.llm_provider} & PROVIDERS)
    live = LiveSettings(uow_factory, defaults_for(settings), settings.llm_provider, available)
    model_choices = ModelChoices(live, usable, local_lister(llm))
    set_game_models = SetGameModels(uow_factory, clock, live, model_choices)
    model = ModelCommand(set_game_models, model_choices, live)
    cost_report = CostReport(uow_factory, clock, live)
    check_spend = CheckSpend(uow_factory, clock, live)
    game_master = None
    if llm is None:
        fights = FightService(uow_factory, clock)
    else:
        access = model_access(llm, uow_factory, clock, live, check_spend)
        story = FightStory(uow_factory, access, clock)
        fights = FightService(
            uow_factory, clock, tactician_for=story.tactician, aftermath=story.aftermath
        )
        game_master = GameMaster(
            uow_factory, access, clock, embedder=embedder, fights=fights, pictures=pictures.queue
        )
    previews = ResolvedVersions()  # shared: one cache of resolved pack versions
    return Services(
        login=Login(uow_factory, hasher, codec, LoginThrottle(clock), clock),
        logout=Logout(uow_factory, codec),
        authenticate=Authenticate(uow_factory, codec, clock),
        create_invite=CreateInvite(uow_factory, codec, clock),
        redeem_invite=RedeemInvite(uow_factory, hasher, codec, clock),
        bootstrap_admin=BootstrapAdmin(uow_factory, hasher, clock),
        list_packs=ListPacks(uow_factory),
        list_archetypes=ListArchetypes(uow_factory),
        list_games=ListGames(uow_factory),
        create_game=CreateGame(uow_factory, clock, seed_source, pictures=pictures.queue),
        list_scenarios=ListScenarios(scenarios),
        start_scenario=StartScenario(uow_factory, clock, seed_source, scenarios),
        archive_game=ArchiveGame(uow_factory),
        load_world=load_world,
        check_spend=check_spend,
        cost_report=cost_report,
        play_commands=PlayCommands(uow_factory, clock),
        commands=CommandRegistry(
            default_commands(cost_report, model), load_world, uow_factory, clock, embedder
        ),
        llm=llm,
        game_master=game_master,
        fights=fights,
        sandbox_fights=FightService(
            uow_factory, clock, aftermath=FightStory(uow_factory, None, clock).aftermath
        ),
        trade=TradeService(uow_factory, clock),
        gear=GearService(uow_factory, clock),
        levelup=LevelUpService(uow_factory, clock),
        dashboard=Dashboard(uow_factory, clock),
        list_users=ListUsers(uow_factory, clock, live),
        user_detail=UserDetail(uow_factory, clock, live),
        create_user=CreateUser(uow_factory, hasher, clock),
        set_disabled=SetDisabled(uow_factory, clock),
        reset_password=ResetPassword(uow_factory, hasher, clock),
        set_limits=SetLimits(uow_factory, clock, live),
        audit_log=AuditLog(uow_factory),
        office=office_services(uow_factory, clock),
        search_games=SearchGames(uow_factory),
        inspect_game=InspectGame(uow_factory),
        archive_game_admin=ArchiveGameAsAdmin(uow_factory, clock),
        delete_game=DeleteGame(uow_factory, clock),
        export_game=ExportGame(uow_factory, clock),
        owned_game=OwnedGame(uow_factory),
        browse_data=BrowseData(uow_factory),
        set_game_models=set_game_models,
        model_choices=model_choices,
        upload_pack=UploadPack(uow_factory, clock),
        publish_draft=PublishDraft(uow_factory, clock),
        discard_draft=DiscardDraft(uow_factory, clock),
        export_version=ExportVersion(uow_factory),
        pack_versions=ListPackVersions(uow_factory),
        browse_entries=BrowseEntries(uow_factory, previews),
        pack_overview=ShowPackOverview(uow_factory, previews),
        show_entry=ShowEntry(uow_factory, previews),
        set_default_pack=SetDefaultPack(uow_factory, clock, live),
        live=live,
        settings_view=SettingsView(
            uow_factory, live, settings.llm_provider, providers_set(settings)
        ),
        save_models=SaveModels(uow_factory, clock, live, model_choices),
        save_prices=SavePrices(uow_factory, clock, live),
        save_default_limits=SaveDefaultLimits(uow_factory, clock, live),
        save_memory=SaveMemory(uow_factory, clock, live),
        embedder=embedder,
        show_recap=ShowRecap(uow_factory, clock),
        clock=clock,
        pictures=pictures,
    )


def build_worker(
    services: Services, uow_factory: UnitOfWorkFactory, kinds: set[JobKind] | None = None
) -> RunNextJob:
    """The worker's job runner, with a handler for every kind it can do."""
    handlers: dict[JobKind, Handler] = {}
    if services.embedder is not None:
        handlers["embed"] = EmbedDocs(uow_factory, services.embedder).handle
    llm, clock, live = services.llm, services.clock, services.live
    if llm is not None:
        access = model_access(llm, uow_factory, clock, live, services.check_spend)
        keeper = MemoryPass(uow_factory, access, clock, pictures=services.pictures.queue)
        handlers["memory_pass"] = keeper.handle
        recap = PrepareRecap(uow_factory, access, clock)
        handlers["recap"] = recap.handle
    pictures = services.pictures
    if pictures.generator is not None:
        maker = MakePicture(
            uow_factory, pictures.generator, pictures.subjects, clock, pictures.pause
        )
        handlers["picture"] = maker.handle
    return RunNextJob(uow_factory, handlers, clock, kinds=kinds, pause=pictures.pause)

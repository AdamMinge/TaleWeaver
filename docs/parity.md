# Feature parity with InfinityRoll

Each feature in the spec's Section 9 checklist, with the tests that prove it.
`tests/test_parity.py` checks that every test named here exists, so this map can't rot.
When you change a feature, update its row.

## Exploration

| Feature | Tests |
|---|---|
| Free-text actions | `packages/server/tests/test_game_master.py::test_turn_plans_resolves_narrates_and_records_in_one_go` `packages/server/tests/test_play_ws.py::test_action_streams_then_commits` |
| Rolls in success, partial and fail colours | `packages/server/tests/test_resolve.py::test_roll_lines_carry_their_tone` `web/src/pages/Play.test.tsx::"story blocks are drawn by kind"` |
| Change lines for items, coin and XP | `packages/server/tests/test_resolve.py::test_coin_and_xp_come_from_tiers` `packages/server/tests/test_resolve.py::test_changes_reports_only_differences` `packages/server/tests/test_fight.py::test_victory_is_narrated_and_recorded` |
| Change lines for quests and leads | `packages/server/tests/test_resolve.py::test_entities_create_update_move_and_secret_lines` `packages/server/tests/test_resolve.py::test_a_lead_gets_a_line_when_found_and_when_followed` |
| NPC dialogue in each speaker's colour | `packages/server/tests/test_narration.py::test_parse_paragraphs_dialogue_and_suggestions` `web/src/pages/Play.test.tsx::"each speaker keeps a voice of their own"` |
| Numbered suggested moves; a number picks one | `web/src/pages/Play.test.tsx::"an action is sent, the GM thinks, and suggestions come back as buttons"` `web/src/pages/Play.test.tsx::"typing a number picks that suggestion"` |

## Game options

| Feature | Tests |
|---|---|
| Narration language | `web/src/pages/pages.test.tsx::"sends the pack, class, names and options, then plays"` `web/src/pages/pages.test.tsx::"the narration language must be 2 to 30 letters"` `packages/protocol/tests/test_messages.py::test_the_narration_language_is_short_text` `packages/server/tests/test_context.py::test_roll_frequency_and_suggestions_switches` |
| Suggestions on or off | `packages/server/tests/test_context.py::test_roll_frequency_and_suggestions_switches` `web/src/pages/pages.test.tsx::"sends the pack, class, names and options, then plays"` |
| Roll frequency | `packages/server/tests/test_context.py::test_roll_frequency_and_suggestions_switches` |
| Permadeath | `packages/server/tests/test_fight.py::test_a_defeat_with_permadeath_ends_the_game` `packages/server/tests/test_fight.py::test_settle_with_permadeath` |
| Pack, class, hero name and premise at creation | `web/src/pages/pages.test.tsx::"starts on the server's default pack and needs a hero name"` `web/src/pages/pages.test.tsx::"sends the pack, class, names and options, then plays"` `packages/server/tests/test_create_game.py::test_create_game_sets_up_hero_gear_purse_clock_and_dice` |

## Combat

| Feature | Tests |
|---|---|
| The timeline fight screen | `web/src/screens/fight.test.tsx::"the one acting is marked, in the turn order and on their card"` `packages/engine/tests/combat/test_timeline.py::test_initial_schedule_uses_speed_and_initiative` `packages/server/tests/test_play_ws.py::test_a_fight_from_start_to_victory_over_the_wire` |
| The player picks for party members | `packages/server/tests/test_fight.py::test_view_lists_the_heroes_choices` `packages/server/tests/test_fight.py::test_the_player_picks_for_companions_too` `web/src/screens/fight.test.tsx::"number keys pick moves, then targets"` |
| The tactician plays bosses | `packages/server/tests/test_fight.py::test_boss_turns_ask_the_tactician` `packages/server/tests/test_fight.py::test_a_failing_tactician_falls_back_to_the_policy` |
| The loot screen after a win | `packages/server/tests/test_fight.py::test_a_won_fight_sends_the_loot_screen_before_the_aftermath` `web/src/screens/fight.test.tsx::"loot lists what dropped; Continue closes, Gear opens the gear screen"` `web/src/play/state.test.ts::"loot from the fight waits for the fight to close"` |
| The aftermath narration | `packages/server/tests/test_fight.py::test_victory_is_narrated_and_recorded` `packages/server/tests/test_fight.py::test_a_failed_aftermath_keeps_the_results_and_says_so_plainly` |

## Shops (`/shop [merchant]`)

| Feature | Tests |
|---|---|
| Wares and the bag side by side | `web/src/screens/shop.test.tsx::"the wares, the bag and the purse are drawn"` `packages/server/tests/test_play_ws.py::test_shop_over_the_wire` |
| A basket for buying and selling | `web/src/screens/shop.test.tsx::"+ and − send the whole basket"` `packages/server/tests/test_trade.py::test_basket_is_clamped` |
| A comparison card against what someone wears | `packages/server/tests/test_trade.py::test_compare_card_for_the_chosen_member` `web/src/screens/shop.test.tsx::"the chosen line's card shows what it is and what it changes"` |
| One haggle per merchant per day | `packages/server/tests/test_trade.py::test_haggle_once_a_day_moves_prices_and_saves_the_dice` `packages/engine/tests/test_haggle.py::test_haggle_uses_best_talker_and_attitude_dc` |
| One payment for the whole basket | `packages/server/tests/test_trade.py::test_pay_sells_first_then_buys_all_or_nothing` `web/src/screens/shop.test.tsx::"pay is refused while there is a problem, and sends pay otherwise"` `web/src/screens/shop.test.tsx::"haggle is offered only when the merchant can be haggled with"` |

## Gear (`/gear [who]`, `/inventory`)

| Feature | Tests |
|---|---|
| Slots beside the party bag | `packages/server/tests/test_gear.py::test_view_lists_slots_bag_and_stats` `web/src/screens/forms.test.tsx::"what's worn, the bag and the stats are drawn"` `packages/server/tests/test_commands.py::test_commands_have_one_name` |
| Wear, drink or take off | `packages/server/tests/test_gear.py::test_wear_swaps_and_puts_the_old_item_back` `packages/server/tests/test_gear.py::test_take_off_and_drink` `web/src/screens/forms.test.tsx::"wear, drink and take off send their intents"` |
| Switch member | `web/src/screens/forms.test.tsx::"another member is looked at"` `packages/server/tests/test_play_ws.py::test_gear_over_the_wire` |

## Levelling

| Feature | Tests |
|---|---|
| `/levelup [who]` | `packages/server/tests/test_levelup.py::test_view_counts_points_and_previews_a_staged_plan` `packages/server/tests/test_levelup.py::test_save_applies_all_and_stores_the_line` `web/src/screens/forms.test.tsx::"+ and − stage the plan and send look with all of it"` `web/src/screens/forms.test.tsx::"Save sends save; it's refused while there's a problem or nothing staged"` `packages/server/tests/test_play_ws.py::test_levelup_over_the_wire` |
| `/raise`, `/train`, `/learn <thing> [on who]` | `packages/server/tests/test_levelup.py::test_raise_train_learn_commands` `packages/server/tests/test_catalog.py::test_spend_commands_list_what_can_be_raised_trained_or_learned` |

## Camp (`/camp`)

| Feature | Tests |
|---|---|
| HP, XP and points | `packages/server/tests/test_levelup.py::test_camp_view` `web/src/screens/forms.test.tsx::"the party is drawn, the fallen marked"` |
| Shortcuts to gear and level-up | `web/src/screens/forms.test.tsx::"gear and level up open for the member"` `web/src/screens/forms.test.tsx::"keys: g, l and r act for the chosen member"` |
| Rest, judged by the GM | `web/src/pages/Play.test.tsx::"camp's Rest closes the camp and asks the GM to rest"` `packages/server/tests/test_resolve.py::test_rest_restores_and_passes_time` |

## Sheets

| Feature | Tests |
|---|---|
| `/stats`, `/skills`, `/abilities`, `/sheet [who]` | `packages/server/tests/test_commands.py::test_sheet_stats_skills_abilities_gear_for_hero_and_companion` `packages/server/tests/test_commands.py::test_unknown_member_and_ambiguous_prefix_are_command_errors` |
| `/party` | `packages/server/tests/test_commands.py::test_party_lists_every_member` |

## Knowledge

| Feature | Tests |
|---|---|
| `/journal` | `packages/server/tests/test_commands.py::test_journal_shows_known_quests_leads_and_done` |
| `/codex` | `packages/server/tests/test_commands.py::test_codex_lists_and_describes_without_secrets` |
| `/places` | `packages/server/tests/test_commands.py::test_places_marks_here_and_lists_people` |
| `/look <thing>` | `packages/server/tests/test_commands.py::test_look_finds_entity_member_or_item` |
| `/recall <query>` | `packages/server/tests/test_commands.py::test_recall_is_player_safe` `packages/server/tests/test_context.py::test_recall_lookup` |
| `/find <words>` | `packages/server/tests/test_commands.py::test_find_groups_sources_caps_and_hides_secrets` |

## Notes

| Feature | Tests |
|---|---|
| `/note`, `/notes`, `/unnote` | `packages/server/tests/test_commands.py::test_note_notes_unnote_and_errors` `web/src/pages/Play.test.tsx::"the side panel fetches a tab quietly and refreshes it after each turn"` |
| The GM never sees notes | `packages/server/tests/test_game_master.py::test_notes_never_reach_the_gm` |

## Secrets

| Feature | Tests |
|---|---|
| Hidden from the journal, codex and searches until revealed | `packages/server/tests/test_commands.py::test_revealing_makes_it_show` `packages/server/tests/test_commands.py::test_facts_and_summaries_naming_a_secret_stay_hidden` `packages/server/tests/test_catalog.py::test_codex_and_look_never_list_secrets` `packages/server/tests/test_game_master.py::test_secret_quest_produces_no_story_line` |

## Memory

| Feature | Tests |
|---|---|
| The "Previously:" recap | `packages/server/tests/test_recap.py::test_prepare_writes_the_recap_from_non_secret_material` `packages/server/tests/test_recap.py::test_show_once_per_turn` `packages/server/tests/test_play_ws.py::test_connect_shows_previously_after_the_backlog` |
| The memory keeper | `packages/server/tests/test_memory_pass.py::test_pass_reads_the_oldest_batch_and_moves_the_cursor` `packages/server/tests/test_memory_pass.py::test_superseding_a_fact` `packages/server/tests/test_game_master.py::test_turn_enqueues_a_pass_when_the_window_is_full` |

## Diagnostics

| Feature | Tests |
|---|---|
| `/retry` | `packages/server/tests/test_play_ws.py::test_retry_command_retells` `packages/server/tests/test_game_master.py::test_retell_appends_new_telling` |
| `/cost` (this player's spend) | `packages/server/tests/test_play_ws.py::test_cost_command_shows_the_budget` `packages/server/tests/test_commands.py::test_cost_still_answers` |
| `/debug` for admins only | `packages/server/tests/test_commands.py::test_debug_for_admin_only` `packages/server/tests/test_commands.py::test_debug_shows_the_turns_own_usage` |

## Packs

| Feature | Tests |
|---|---|
| Warhammer Fantasy, the default | `packages/server/tests/test_default_pack_bootstrap.py::test_bootstrap_sets_warhammer_as_default_once` `tests/test_builtin_packs.py::test_builtin_pack_resolves_cleanly` `packages/server/tests/test_create_game.py::test_create_and_load_a_warhammer_game_in_postgres` |
| Witcher | `tests/test_builtin_packs.py::test_builtin_pack_resolves_cleanly` `tests/test_builtin_packs.py::test_builtin_economy_sanity` |

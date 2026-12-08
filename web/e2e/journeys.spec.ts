/** What a player does, in a real browser against a real server (tests/web_e2e_server.py).
 * The first journey talks to the scripted GM and uses its replies in order; the rest start
 * test-mode scenarios, which need no GM. Screenshots land in test-results/ for a human eye. */
import { expect, test, type Page } from "@playwright/test";

test.describe.configure({ mode: "serial" });

async function logIn(page: Page): Promise<void> {
  await page.goto("/");
  await page.getByLabel("Username").fill("mira");
  await page.getByLabel("Password").fill("correct horse");
  await page.getByRole("button", { name: "Enter" }).click();
  await expect(page.getByRole("button", { name: "New game" })).toBeVisible();
}

async function say(page: Page, text: string): Promise<void> {
  await page.getByRole("textbox", { name: "What do you do?" }).fill(text);
  await page.keyboard.press("Enter");
}

async function scenario(page: Page, title: RegExp): Promise<void> {
  await page.goto("/test");
  await page.getByRole("button", { name: title }).click();
  await expect(page.getByRole("dialog")).toBeVisible();
}

const shot = (page: Page, name: string) => page.screenshot({ path: test.info().outputPath(`${name}.png`) });

test("a wrong password is refused", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Username").fill("mira");
  await page.getByLabel("Password").fill("not the password");
  await page.getByRole("button", { name: "Enter" }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(page.getByRole("button", { name: "New game" })).toHaveCount(0);
});

test("a new game: the opening, a turn, a fight won and its spoils", async ({ page }) => {
  await logIn(page);
  await page.getByRole("button", { name: "New game" }).click();
  await page.getByLabel("Hero name").fill("Ulrich Brandt");
  await shot(page, "01-new-game");
  await page.getByRole("button", { name: "Begin the tale" }).click();

  await expect(page.getByText(/Rain hammers the slate roofs of Wendt/)).toBeVisible();
  await expect(page.getByText("Mind the third plank. It bites.")).toBeVisible();
  await expect(page.getByRole("button", { name: /Head for the Drowned Rat/ })).toBeVisible();
  await shot(page, "02-opening");

  await say(page, "2"); // the second suggestion
  await expect(page.getByText(/Wolves have been taking sheep on the north road/)).toBeVisible();
  await expect(page.getByText(/Presence \d+ vs \d+/)).toBeVisible();
  await shot(page, "03-turn");

  await say(page, "1"); // take the north road
  const fight = page.getByRole("dialog", { name: "Fight" });
  await expect(fight).toBeVisible();
  await expect(fight.getByRole("region", { name: "Foes" })).toContainText("Wolf");
  const ways = fight.getByRole("group", { name: "How to meet them" }); // before the first blow
  await expect(ways.getByRole("button", { name: /Talk them down/ })).toBeVisible();
  await shot(page, "04-approach");
  await ways.getByRole("button", { name: /^1\s*Fight/ }).click();
  await expect(fight.getByRole("group", { name: "Moves" })).toBeVisible();
  await shot(page, "04-fight");
  for (let i = 0; i < 40 && !(await fight.getByRole("button", { name: "Continue" }).count()); i++) {
    const attack = fight.getByRole("button", { name: /^1\s*Attack/ });
    if (await attack.isEnabled().catch(() => false)) await attack.click();
    await page.waitForTimeout(150);
  }
  await expect(fight.getByText("Victory", { exact: true })).toBeVisible();
  await shot(page, "05-victory");
  await fight.getByRole("button", { name: "Continue" }).click();

  const spoils = page.getByRole("dialog", { name: "Spoils" });
  await expect(spoils).toContainText("Wolf Pelt");
  await shot(page, "06-spoils");
  await spoils.getByRole("button", { name: "Continue" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByText(/The last wolf limps into the dark/)).toBeVisible();
  await shot(page, "07-after");
});

test("two wolves: an attack asks whom, a foe card answers", async ({ page }) => {
  await logIn(page);
  await scenario(page, /Fight · two wolves/);
  const fight = page.getByRole("dialog", { name: "Fight" });
  await fight.getByRole("button", { name: /^1\s*Attack/ }).click();
  await expect(fight.getByText("Attack → whom?")).toBeVisible();
  await shot(page, "10-aim");
  const before = await fight.getByRole("list", { name: "Turn order" }).textContent();
  await fight.getByRole("button", { name: /^Target Wolf/ }).first().click();
  await expect(fight.getByText("Attack → whom?")).toHaveCount(0);
  await expect(fight.getByRole("list", { name: "Turn order" })).not.toHaveText(before ?? "");
});

test("the shop: a draught bought and paid for", async ({ page }) => {
  await logIn(page);
  await scenario(page, /Shop · haggle and pay/);
  const shop = page.getByRole("dialog", { name: "Shop" });
  const wares = shop.getByRole("region", { name: "Wares" });
  await wares.getByRole("button", { name: "One more Healing Draught" }).click();
  await expect(shop.getByText(/Buying: Healing Draught/)).toBeVisible();
  await shop.getByRole("button", { name: "Haggle" }).click();
  await expect(shop.getByRole("button", { name: "Haggle" })).toHaveCount(0);
  await shot(page, "20-shop-basket");
  await shop.getByRole("button", { name: "Pay" }).click();
  await expect(shop.getByText(/buys Healing Draught/)).toBeVisible();
  await expect(shop.getByText("Basket empty")).toBeVisible();
  await shot(page, "21-shop-paid");
});

/** The first picture inside `scope` has loaded: drawn by the browser, not just asked for. */
async function pictureShows(scope: ReturnType<Page["locator"]>): Promise<void> {
  const img = scope.locator("[data-picture] img").first();
  await expect(img).toBeVisible({ timeout: 20_000 }); // queued (202), made, asked again
  await expect.poll(() => img.evaluate((e) => (e as HTMLImageElement).naturalWidth)).toBeGreaterThan(0);
}

test("pictures appear in the shop and the fight", async ({ page }) => {
  await logIn(page);
  await scenario(page, /Shop · haggle and pay/);
  await pictureShows(page.getByRole("dialog", { name: "Shop" }).getByRole("region", { name: "Wares" }));
  await shot(page, "22-shop-pictures");
  await scenario(page, /Fight · two wolves/);
  await pictureShows(page.getByRole("dialog", { name: "Fight" }).getByRole("region", { name: "Foes" }));
  await shot(page, "23-fight-pictures");
});

test("gear: a mail shirt is worn", async ({ page }) => {
  await logIn(page);
  await scenario(page, /Gear · swap and compare/);
  const gear = page.getByRole("dialog", { name: "Gear" });
  await gear.getByRole("button", { name: "Mail Shirt", exact: true }).click();
  await expect(gear.getByRole("region", { name: "If worn" })).toContainText("Mail Shirt");
  await gear.getByRole("button", { name: "Wear Mail Shirt" }).click();
  await expect(gear.getByRole("region", { name: "Worn", exact: true })).toContainText("Mail Shirt");
  await shot(page, "30-gear");
});

test("level up: a point staged, previewed and saved", async ({ page }) => {
  await logIn(page);
  await scenario(page, /Level-up · points to spend/);
  const level = page.getByRole("dialog", { name: "Level up" });
  await expect(level.getByText("3 attribute")).toBeVisible();
  await level.getByRole("button", { name: "Raise Might" }).click();
  await expect(level.getByText("2 attribute")).toBeVisible();
  await expect(level.getByRole("region", { name: "Attributes" })).toContainText("+1");
  await shot(page, "40-levelup-staged");
  await level.getByRole("button", { name: "Save" }).click();
  await expect(level.getByRole("button", { name: "Save" })).toBeDisabled();
  await expect(level.getByRole("region", { name: "Attributes" })).toContainText("5");
  await shot(page, "41-levelup-saved");
});

test("camp: the party at a glance, and gear opened for a member", async ({ page }) => {
  await logIn(page);
  await scenario(page, /Camp · after a hard fight/);
  const camp = page.getByRole("dialog", { name: "Camp" });
  await expect(camp.getByRole("listitem", { name: "Mira" })).toContainText("3 points");
  await shot(page, "50-camp");
  await camp.getByRole("button", { name: "Gear for Hal" }).click();
  const gear = page.getByRole("dialog", { name: "Gear" });
  await expect(gear).toContainText("Hal");
});

test("a narrow window: the journal is a drawer and a fight still fits", async ({ page }) => {
  await page.setViewportSize({ width: 900, height: 700 });
  await logIn(page);
  await scenario(page, /Fight · party of three/);
  const fight = page.getByRole("dialog", { name: "Fight" });
  const attack = fight.getByRole("button", { name: /^1\s*Attack/ });
  await attack.scrollIntoViewIfNeeded();
  await expect(attack).toBeInViewport();
  await shot(page, "60-narrow-fight");
  const wide = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
  expect(wide).toBeLessThanOrEqual(0);

  await page.keyboard.press("Escape"); // a fight can't be closed mid-way: the sheet stays
  await expect(fight).toBeVisible();
});

test("a narrow window: the journal opens as a drawer", async ({ page }) => {
  await page.setViewportSize({ width: 900, height: 700 });
  await logIn(page);
  await scenario(page, /Camp · after a hard fight/);
  await page.getByRole("dialog", { name: "Camp" }).getByRole("button", { name: "Close" }).click();
  const journal = page.getByRole("complementary", { name: "Journal" });
  await expect(journal).not.toBeInViewport();
  await page.getByRole("button", { name: "Journal" }).click();
  await expect(journal).toBeInViewport({ ratio: 1 });
  await expect(journal.getByRole("region", { name: "Party" })).toContainText("Hal");
  await shot(page, "61-narrow-drawer");
  await journal.getByRole("button", { name: "Close" }).click();
  await expect(journal).not.toBeInViewport();
});

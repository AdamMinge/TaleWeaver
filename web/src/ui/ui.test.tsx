import { render, screen } from "@testing-library/react";
import { Bar, Rows, Sigil } from "./index";

test("a bar clamps its fill and says its numbers", () => {
  const { container } = render(<Bar value={45} max={30} kind="hp" />);
  const fill = container.querySelector<HTMLElement>(".bar-fill")!;
  expect(fill.style.width).toBe("100%");
  expect(screen.getByRole("meter")).toHaveAttribute("aria-valuenow", "45");
  render(<Bar value={-3} max={0} kind="mp" />);
  expect(container.ownerDocument.querySelectorAll<HTMLElement>(".bar-fill")[1]!.style.width).toBe("0%");
});

test("rows with an empty value are headings", () => {
  render(<Rows rows={[["Weapons", ""], ["Sword", "1"]]} />);
  expect(screen.getByRole("heading", { name: "Weapons" })).toBeInTheDocument();
  expect(screen.getByText("Sword")).toBeInTheDocument();
});

test("a sigil shows the initials", () => {
  render(<Sigil name="Mira of Talabheim" />);
  expect(screen.getByText("MT")).toBeInTheDocument();
});

// The agreement box at Pay (18 Dec 2026): the square shoppers see is our own span, so it shows
// even when a browser or a content blocker hides the real checkbox, and the label still ticks it.
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, describe, expect, it } from "vitest";
import { ConsentBox } from "./Privacy";

function Box() {
  const [checked, setChecked] = useState(false);
  return <ConsentBox id="card-agree" checked={checked} onChange={setChecked}>I agree.</ConsentBox>;
}

afterEach(cleanup);

describe("agreement box", () => {
  it("draws its own square beside the checkbox and ticks from the label", () => {
    const { container } = render(<Box />);
    const box = screen.getByRole("checkbox", { name: "I agree." }) as HTMLInputElement;
    const square = container.querySelector(".agree-box");
    expect(square).not.toBeNull();
    expect(square?.getAttribute("aria-hidden")).toBe("true");
    expect(box.nextElementSibling).toBe(square);
    fireEvent.click(screen.getByText("I agree."));
    expect(box.checked).toBe(true);
  });

  it("keeps the word consent out of its class and id", () => {
    const { container } = render(<Box />);
    expect(container.innerHTML).not.toMatch(/consent/i);
  });
});

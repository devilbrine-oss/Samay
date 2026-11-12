import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { PlaceholderBanner } from "@/components/PlaceholderBanner";

// tests/setup.ts pins NEXT_PUBLIC_USE_MOCKS=0, so visibility is kind-driven here.
describe("PlaceholderBanner", () => {
  it("appears for placeholder data", () => {
    render(<PlaceholderBanner kind="placeholder" />);
    expect(screen.getByTestId("placeholder-banner")).toHaveTextContent(
      "Placeholder data — not a SAMAY measurement",
    );
  });

  it("appears for synthetic data", () => {
    render(<PlaceholderBanner kind="synthetic" />);
    expect(screen.getByTestId("placeholder-banner")).toBeInTheDocument();
  });

  it("is announced as a note for assistive technology", () => {
    render(<PlaceholderBanner kind="placeholder" />);
    expect(screen.getByRole("note")).toBeInTheDocument();
  });

  it("stays hidden for measured and live data", () => {
    const { container: measured } = render(<PlaceholderBanner kind="measured" />);
    expect(measured).toBeEmptyDOMElement();
    const { container: live } = render(<PlaceholderBanner kind="live" />);
    expect(live).toBeEmptyDOMElement();
    const { container: none } = render(<PlaceholderBanner />);
    expect(none).toBeEmptyDOMElement();
  });
});

import { render, screen } from "@testing-library/react";
import { ErrorText } from "@/components/providers";
import { ApiError } from "@/lib/api";

// Duplicate warnings (docs/DECISIONS.md D-ACC-1): a match the user may open links to it; one outside their record scope
// shows only its kind and reasons, never a number or a link. Fictitious data.
describe("duplicate warnings", () => {
  it("links matches in scope and hides the ones outside it", () => {
    const err = new ApiError({
      type: "about:blank", title: "Unprocessable", status: 422, code: "ProbableDuplicate",
      detail: "Probable duplicate found. Review the matches or save with an override reason.",
      matches: [
        { ref: "MSMC8-9001", kind: "MEMBER", reasons: ["mobile"], id: "m-1", outside_scope: false },
        { ref: null, kind: "MEMBER", reasons: ["PAN"], id: null, outside_scope: true },
      ],
    });
    render(<ErrorText error={err} />);
    expect(screen.getByRole("link", { name: "MSMC8-9001" })).toHaveAttribute("href", "/members/m-1");
    expect(screen.getByText(/a member you don't have access to/)).toHaveTextContent("(matched on PAN)");
    expect(screen.getAllByRole("link")).toHaveLength(1);
  });
});

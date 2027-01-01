# Open-source research

For unfamiliar or complex features, research existing open-source projects on GitHub before implementing. Compare their approaches, architecture, licenses, and trade-offs. Choose the most suitable solution for the current project instead of reinventing the wheel.

# UI design decisions log

Applies when the task visibly changes a user interface, web or app. Otherwise do not mention the log at all.

End the final response with a section "Design Decisions Log": the aesthetic, layout and interaction decisions you made that the request did not specify, so the user can ask for precise changes.

1. Decisions made outside the original requirements
2. Layout and structure choices, with the reason
3. Alternatives considered and rejected, with the reason
4. Color, typography, spacing, effects and motion, with the reason

At most 20 lines, one line per decision. Group small choices, keep those the user is most likely to want to change, leave out empty parts, paste no code, and do not repeat the log in progress messages.

In a Paseo chain only the agent that builds the UI writes it, inside its packet (at most 8 lines and 800 characters, within the packet's own limit); reviewers, scouts and researchers never do. Lead carries the decisions into its final report.

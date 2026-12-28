# Evidence: tests/dashboard/check-layout.mjs; UI templates
# Reviewed baseline: 604688dfb2b1978d0b45deff48269f03f20db4f8 (MQTT PR #39); live installation not yet compared.
@acceptance
Feature: Touchscreen layout and feedback
  The reference touchscreen is 720 by 1280 pixels in portrait.
  Regular user-facing pages fit inside the viewport above the fixed status bar without scrolling.
  Only Maintenance, System checks and Restart confirm may scroll.
  Scenarios describe observable outcomes rather than a transport or application architecture.

  Background:
    Given the touchscreen viewport is 720 pixels wide and 1280 pixels high

  @touchscreen_001
  Scenario Outline: Keep every page usable
    When "<page>" is displayed
    Then its content is not clipped by fixed containers
    And every page except Maintenance, System checks and Restart confirm fits above the status bar without scrolling
    And actionable controls can be reached

    Examples:
      | page                 |
      | Home                 |
      | Sound                |
      | Lighting             |
      | Help                 |
      | PIN entry            |
      | Maintenance          |
      | System checks        |
      | Restart confirm      |
      | Lighting unavailable |
      | Wake shield          |

  @touchscreen_002
  Scenario: Reject a lighting layout that exceeds the viewport
    Given enough visible scenes to exceed the viewport
    When Lighting is displayed
    Then the viewport check reports overflowing content

  @baseline @touchscreen_003
  Scenario: Hide dashboard chrome
    When a dashboard page is displayed
    Then no dashboard sidebar or app bar is shown

  @baseline @touchscreen_004
  Scenario: Avoid touch text selection
    When scene controls or the status bar are held or tapped
    Then their text is not selected

  @baseline @touchscreen_005
  Scenario: Disabled controls cannot request actions
    Given a scene control is disabled by controller or power availability
    When I tap it
    Then no scene start is requested

  @baseline @touchscreen_006
  Scenario: Show active and inactive appearance
    Given a configured scene changes from inactive to running
    When its button is refreshed
    Then its appearance changes from the configured inactive style to the active style

  @baseline @touchscreen_007
  Scenario: Keep the help QR within the page
    Given a help URL is configured
    When Help is displayed
    Then the QR image fits within the page width without clipping

  @baseline @touchscreen_008
  Scenario: Abandoned status-bar holds cannot open maintenance later
    Given a status-bar hold is in progress
    When that status bar is removed from the displayed interface
    Then the abandoned hold cannot later open PIN entry

  @touchscreen_009
  Scenario: Home keys open Sound, Lights and Help pages
    Given Home is displayed
    Then Sound and Lights are double-height keys with the same 32 pixel gap as other Home buttons
    And Help is below All off on Home
    When I tap Sound and then Back
    Then Home is selected without hardware commands
    When I tap Lights and return Home
    Then Home is selected without hardware commands
    When I tap Help
    Then Help is displayed without hardware commands
    When I tap Back to Home
    Then Home is selected without hardware commands

  @touchscreen_010
  Scenario Outline: Use consistent titles on key pages
    When I open the page titled "<page title>"
    Then its title matches the standard page title style

    Examples:
      | page title  |
      | Home        |
      | Sound       |
      | Lights      |
      | Maintenance |
      | Help        |

@acceptance
Feature: Main hall colour mixer
  Operators adjust a shared colour combination without affecting Stage lighting.

  @approved_change @colour_mixer_001
  Scenario: Open the mixer from White and return to Lights
    Given the main hall mixer is ready with White and Stage Full running
    When Mixed is tapped
    Then the mixer shows five option rows with the default choices highlighted
    And the default colour combination replaces White while Stage Full stays active
    When the mixer Back button is tapped
    Then Lights shows Mixed highlighted and White unhighlighted
    And reopening the mixer leaves its animation running

  @approved_change @colour_mixer_002
  Scenario Outline: Change each option group immediately
    Given the main hall mixer is open with default choices
    When <option> is chosen in the <group> mixer row
    Then the matching colour combination runs with that option highlighted
    And White can replace the changed combination

    Examples:
      | group      | option   |
      | Palette    | RGB      |
      | Palette    | Spooky   |
      | Order      | Sequence |
      | Layout     | Together |
      | Transition | Snap     |
      | Speed      | Slow     |

  @approved_change @colour_mixer_003
  Scenario: An unavailable combination leaves working lighting alone
    Given the main hall mixer is open with an unavailable RGB combination
    Then the RGB option is disabled with an explanation
    When the unavailable combination is requested directly
    Then the request is rejected and the current combination keeps running

  @approved_change @colour_mixer_004
  Scenario: Lighting power cycle restores the mixer defaults
    Given the main hall mixer has been changed to RGB
    When lighting power is switched off and on again
    Then reopening Mixed starts the default combination with default options highlighted

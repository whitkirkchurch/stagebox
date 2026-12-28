# Evidence: _scenes.js; docs/qlcplus-colour-cycle.md
# Reviewed baseline: 604688dfb2b1978d0b45deff48269f03f20db4f8 (MQTT PR #39); live installation not yet compared.
@acceptance
Feature: Configured colour-cycle scenes
  Operators select colour-cycle scenes with configured palettes and patterns.
  Scenarios describe observable outcomes rather than a transport or application architecture.

  Background:
    Given the lighting controller is ready and all lighting supplies are available

  @approved_change @colour_cycles_001
  Scenario Outline: Select each configured colour-cycle combination
    Given an available inactive colour-cycle scene with palette <palette>, order <order>, layout <layout>, transition <transition> and speed <speed>
    When that scene is selected
    Then the lighting controller is asked to run the scene matching all five configured choices
    And that scene is highlighted

    Examples:
      | palette | order | layout | transition | speed |
      | rainbow | sequence | together | fade | slow |
      | rainbow | sequence | together | fade | fast |
      | rainbow | sequence | together | snap | slow |
      | rainbow | sequence | together | snap | fast |
      | rainbow | sequence | mixed | fade | slow |
      | rainbow | sequence | mixed | fade | fast |
      | rainbow | sequence | mixed | snap | slow |
      | rainbow | sequence | mixed | snap | fast |
      | rainbow | random | together | fade | slow |
      | rainbow | random | together | fade | fast |
      | rainbow | random | together | snap | slow |
      | rainbow | random | together | snap | fast |
      | rainbow | random | mixed | fade | slow |
      | rainbow | random | mixed | fade | fast |
      | rainbow | random | mixed | snap | slow |
      | rainbow | random | mixed | snap | fast |
      | RGB | sequence | together | fade | slow |
      | RGB | sequence | together | fade | fast |
      | RGB | sequence | together | snap | slow |
      | RGB | sequence | together | snap | fast |
      | RGB | sequence | mixed | fade | slow |
      | RGB | sequence | mixed | fade | fast |
      | RGB | sequence | mixed | snap | slow |
      | RGB | sequence | mixed | snap | fast |
      | RGB | random | together | fade | slow |
      | RGB | random | together | fade | fast |
      | RGB | random | together | snap | slow |
      | RGB | random | together | snap | fast |
      | RGB | random | mixed | fade | slow |
      | RGB | random | mixed | fade | fast |
      | RGB | random | mixed | snap | slow |
      | RGB | random | mixed | snap | fast |
      | spooky | sequence | together | fade | slow |
      | spooky | sequence | together | fade | fast |
      | spooky | sequence | together | snap | slow |
      | spooky | sequence | together | snap | fast |
      | spooky | sequence | mixed | fade | slow |
      | spooky | sequence | mixed | fade | fast |
      | spooky | sequence | mixed | snap | slow |
      | spooky | sequence | mixed | snap | fast |
      | spooky | random | together | fade | slow |
      | spooky | random | together | fade | fast |
      | spooky | random | together | snap | slow |
      | spooky | random | together | snap | fast |
      | spooky | random | mixed | fade | slow |
      | spooky | random | mixed | fade | fast |
      | spooky | random | mixed | snap | slow |
      | spooky | random | mixed | snap | fast |

  @approved_change @colour_cycles_002
  Scenario: Default colour-cycle choices
    Given a colour-cycle scene omits its palette, order, layout, transition and speed
    When that available inactive scene is selected
    Then it selects rainbow, random, mixed, fade and fast

  @approved_change @colour_cycles_003
  Scenario: Unrecognised colour-cycle choices are rejected
    Given all five choices use unrecognised values
    When that invalid configuration is applied
    Then it is rejected with an unsupported mixer diagnostic

  @baseline @colour_cycles_004
  Scenario: Highlight only the matching cycle
    Given two configured colour-cycle scenes differ
    When the controller reports only one as running
    Then only that scene is highlighted

  @approved_change @colour_cycles_005
  Scenario: Stopping one cycle leaves another alone
    Given two colour-cycle scenes run in independent zones
    When one is requested to stop
    Then the other is not stopped or restarted

  @approved_change @colour_cycles_006
  Scenario: Replace an ordinary scene with a cycle
    Given an ordinary scene is active in an exclusive layer containing a colour-cycle scene
    When the available colour-cycle scene is selected
    Then the ordinary scene is stopped before the colour-cycle scene is started

  @approved_change @colour_cycles_007
  Scenario: Report an unavailable cycle
    Given a configured colour-cycle scene is unavailable at the controller
    And its brightness layer remains available
    When it is selected
    Then it is not started
    And a diagnostic identifies the unavailable cycle

  @approved_change @colour_cycles_008
  Scenario: Reselecting an active exclusive cycle does not restart animation
    Given a colour-cycle scene is the only active scene in its exclusive layer
    When it is selected again
    Then no lighting or supply action is caused by that selection
    And the animation is not restarted

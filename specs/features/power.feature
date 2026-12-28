# Evidence: _switches.js; shelly_power_toggle.js; scene_ui_sync.js; plug.test.mjs
# Reviewed baseline: 604688dfb2b1978d0b45deff48269f03f20db4f8 (MQTT PR #39); live installation not yet compared.
@acceptance
Feature: Named supply controls and lighting gates
  All required lighting supplies must be reachable, on and settled before scene selection.
  Scenarios describe observable outcomes rather than a transport or application architecture.

  @baseline @power_001
  Scenario: Operate without power-controlled supplies
    Given no supply is configured
    And the lighting controller is ready
    When Lighting is displayed
    Then no Power section is shown
    And lighting is not gated by supply state

  @baseline @power_002
  Scenario: Display named supplies first
    Given named supplies are configured
    When Lighting is displayed
    Then Power is the first section
    And each supply has its own button in configuration order

  @baseline @power_003
  Scenario: Power on starts no scenes
    Given a reachable lighting supply is settled off
    When I select its Turn power on control
    Then its desired power becomes on
    And it is requested to turn on
    And no lighting scene is started

  @baseline @power_004
  Scenario: Wait for confirmation before enabling lighting
    Given the controller is ready
    And a lighting supply has been asked to turn on but is still confirmed off
    When Lighting is displayed
    Then scene, layer Off and All off controls are disabled
    And that supply's toggle is disabled
    And Help is enabled

  @baseline @power_005
  Scenario: Enable lighting after all supplies confirm on
    Given the controller is ready
    And all other lighting supplies are on, reachable and settled
    When the remaining supply confirms the requested on state
    Then scene, layer Off and All off controls become enabled

  @baseline @power_006
  Scenario: Stop lighting before requesting supply off
    Given the controller is ready
    And a reachable lighting supply is settled on
    When I select its Turn power off control
    Then all available controller cues are requested to stop before the supply is requested off
    And scene controls are disabled immediately

  @baseline @power_007
  Scenario: Do not wait for controller confirmation to request off
    Given the controller is ready and a lighting supply is on
    When power off is selected
    And stop requests have been sent but the controller has not confirmed completion
    Then the supply can be requested off after those stop requests

  @baseline @power_008
  Scenario: Power off still works without controller contact
    Given the lighting controller is unavailable
    And a reachable lighting supply is settled on
    When an off selection is submitted for that supply
    Then the supply is requested off without a controller stop request

  @baseline @power_009
  Scenario: Wait for cues before switching a connected controller's supply off
    Given a lighting supply is on
    And the controller is connected but available cues are not yet known
    When an off selection is submitted
    Then the supply is not requested off by that selection
    And its toggle remains disabled

  @baseline @power_010
  Scenario: Power on does not require controller readiness
    Given a reachable lighting supply is settled off
    And controller cues are not yet known
    When I select Turn power on
    Then that supply is requested on

  @baseline @power_011
  Scenario: Unreachable supply controls are disabled
    Given a supply is unreachable
    When its Power control is displayed
    Then it is labelled Unreachable with the standard disabled grey style
    And its desired power is preserved
    And its last confirmed output is preserved

  @baseline @power_012
  Scenario: Losing contact does not mean output is off
    Given a lighting supply was confirmed on
    When contact with it is lost
    Then its last confirmed output remains on
    And its desired output is preserved
    And scene controls become disabled

  @approved_change @power_013
  Scenario Outline: Describe settled and divergent power states
    Given one configured supply has <state>
    When its button is displayed
    Then it is labelled "<label>"
    And its colour communicates <colour>

    Examples:
      | state                                     | label          | colour  |
      | reachable, desired on, confirmed on        | Turn power off | red     |
      | reachable, desired off, confirmed off      | Turn power on  | green   |
      | reachable, desired on, confirmed off       | Powering on    | neutral |
      | reachable, desired off, confirmed on       | Powering off   | neutral |
      | unreachable, last confirmed on            | Unreachable    | neutral |
      | unreachable, last confirmed off           | Unreachable    | neutral |
      | reachable, output not confirmed           | Unknown        | neutral |

  @baseline @power_014
  Scenario: Direct scene requests cannot bypass the power gate
    Given the controller is ready
    And at least one required lighting supply is off
    When a scene start is requested outside the dashboard
    Then neither the scene nor its base is requested to start

  @baseline @power_015
  Scenario: Direct stop requests remain permitted without power
    Given the controller is ready
    And a required lighting supply is off
    When a configured scene is requested to stop outside the dashboard
    Then that scene is requested to stop

  @baseline @power_016
  Scenario: Unknown supplies cannot be controlled
    When a power request names an unconfigured supply
    Then no configured supply or lighting cue is changed

  @baseline @power_017
  Scenario: All lighting supplies gate shared controls
    Given two lighting supplies are required
    And one is on, reachable and settled
    When the other is off, unreachable or changing state
    Then shared scene controls are disabled

  @baseline @power_018
  Scenario: Independent loads do not gate lighting
    Given the controller is ready and all required lighting supplies are available
    When an independent supply is off or unreachable
    Then scene controls remain enabled

  @baseline @power_019
  Scenario: Independent load power off leaves lighting alone
    Given scenes are active and an independent supply is on and reachable
    When the independent supply is turned off
    Then no lighting scene is stopped or restarted
    And scene selections remain unchanged

  @baseline @power_020
  Scenario: Label each button when multiple supplies exist
    Given supplies labelled "Stage supply" and "Hall supply" are both settled on
    When Power is displayed
    Then buttons read "Stage supply: Turn power off" and "Hall supply: Turn power off"

  @baseline @power_021
  Scenario: Supply control is independent
    Given two reachable supplies
    When one is toggled or confirms a changed output
    Then the other supply's desired and confirmed outputs are unchanged

  @baseline @power_022
  Scenario: Unknown output cannot be toggled while reachable
    Given a supply is reachable but its output is not confirmed
    When its Power control is displayed
    Then it is labelled Unknown and cannot be selected

  @baseline @power_023
  Scenario: Power remains pending until desired and confirmed output agree
    Given a reachable supply has desired off and confirmed on
    When its status is displayed
    Then it remains Powering off with its toggle disabled
    And it is not presented as settled off

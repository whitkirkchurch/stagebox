# Evidence: qlc_ws_status.js; qlc_reply.js; qlc_overlay.js
# Reviewed baseline: 604688dfb2b1978d0b45deff48269f03f20db4f8 (MQTT PR #39); live installation not yet compared.
@acceptance
Feature: Controller availability and scene recovery
  Controller readiness, scene availability and power availability are separate conditions.
  Scenarios describe observable outcomes rather than a transport or application architecture.

  @baseline @controller_001
  Scenario: Wait for available cues before enabling scenes
    Given all lighting supplies are on and reachable
    When the controller becomes connected before available cues are known
    Then scene controls, layer Off and All off remain disabled

  @baseline @controller_002
  Scenario: An empty controller workspace does not enable scenes
    Given all lighting supplies are on and reachable
    When the connected controller exposes no lighting cues
    Then scene controls remain disabled

  @baseline @controller_003
  Scenario: Recover against the current workspace
    Given a scene was available before controller interruption
    When the controller recovers with the same named cue in a changed workspace
    And the inactive scene is selected with lighting power available
    Then the current cue is selected successfully

  @baseline @controller_004
  Scenario: Restore an exclusive scene after controller recovery
    Given an exclusive layer had a selected scene before controller interruption
    And all lighting supplies are on and reachable
    When the controller recovers and that scene is available
    Then its base, if configured, is started before the selected scene

  @baseline @controller_005
  Scenario: Do not restore while a lighting supply is off
    Given an exclusive layer had a selected scene before controller interruption
    And a required supply is off
    When the controller recovers
    Then neither that scene nor its base is started

  @baseline @controller_006
  Scenario: All off prevents restoration
    Given All off was selected before controller interruption
    When the controller recovers
    Then no scene is restored

  @baseline @controller_007
  Scenario: Layer Off prevents restoration for that layer
    Given Stage Off was selected before controller interruption
    And Hall had a selected exclusive scene
    When the controller recovers with lighting power available
    Then Stage remains off
    And Hall's selected scene is restored

  @baseline @controller_008
  Scenario: Periodic checking does not restart a scene
    Given the controller is ready and an exclusive scene is selected
    When the application's periodic controller-state check runs
    Then that check does not start or restart the scene

  @approved_change @controller_009
  Scenario: Reconcile the preferred scene after a controller stop
    Given the preferred scene stopped at the controller
    When the periodic controller-state check completes
    Then the preferred scene remains selected and is requested again

  @baseline @controller_010
  Scenario Outline: Reflect controller scene reports
    Given a configured scene is available
    When the controller reports it as <state>
    Then its button is <highlight>

    Examples:
      | state   | highlight       |
      | running | highlighted     |
      | stopped | not highlighted |

  @baseline @controller_011
  Scenario: Unknown cue reports do not affect configured scenes
    Given configured scenes have established highlights
    When the controller reports an unknown cue running
    Then those highlights do not change

  @baseline @controller_012
  Scenario: Unrecognised cue status does not change highlights
    Given a configured scene has an established highlight
    When the controller reports an unrecognised status for it
    Then its highlight remains unchanged

  @baseline @controller_013
  Scenario: Connection loss disables scene selection
    Given lighting was available
    When contact with the controller is lost
    Then scene selections cannot start lighting

  @baseline @controller_014
  Scenario: Direct requests also respect controller loss
    Given contact with the controller is lost
    When a scene request is submitted outside the dashboard
    Then no scene start is requested

  @baseline @controller_015
  Scenario: Reconnect does not assume all scenes are available
    Given the controller previously exposed several cues
    When it reconnects with a different set of cues
    Then future scene requests use the currently available cues

# Evidence: roles/nodered/files/stagebox/lighting_action.js; tests/acceptance/steps/lighting.mjs
# Reviewed baseline: 604688dfb2b1978d0b45deff48269f03f20db4f8 (MQTT PR #39); live installation not yet compared.
@acceptance
Feature: Selecting and stopping lighting scenes
  Zones have separate exclusive brightness and colour layers.
  Scenarios describe observable outcomes rather than a transport or application architecture.

  Background:
    Given the lighting controller is ready and all lighting supplies are on and reachable
    And Stage is an exclusive layer containing "Full on" and "Half on"
    And both scenes are available

  @baseline @lighting_001
  Scenario: Select an inactive scene
    Given no Stage scene is active
    When I select "Full on"
    Then "Full on" is requested and highlighted

  @baseline @lighting_002
  Scenario: Replace the active exclusive scene
    Given "Full on" is active in Stage
    When I select "Half on"
    Then "Full on" is stopped before "Half on" is started
    And only "Half on" is highlighted in Stage

  @approved_change @lighting_003
  Scenario: Reselecting an active exclusive scene is a no-op
    Given "Full on" is the only active scene in Stage
    When I select "Full on" again
    Then that selection causes no lighting or power action
    And the highlights remain unchanged

  @approved_change @lighting_004
  Scenario: An active scene's base is also left alone
    Given Stage has a running base lighting cue
    And "Full on" is its only active scene
    When I select "Full on" again
    Then neither the scene nor its base is restarted
    And other layers are unaffected

  @approved_change @lighting_005
  Scenario: Select a scene again after turning its layer off
    Given "Full on" was selected and then Stage was turned off
    When I select "Full on"
    Then "Full on" is started and highlighted

  @baseline @lighting_006
  Scenario: Layers operate independently
    Given "Full on" is active in Stage
    And a scene is active in Hall
    When I select "Half on"
    Then the Hall scene is not stopped or restarted
    And its highlight remains unchanged

  @approved_change @lighting_007
  Scenario: Colour scenes in a zone are exclusive
    Given Hall permits one colour scene at a time
    And one Hall scene is active
    When I select a different Hall scene
    Then the second scene is started
    And the first scene is stopped

  @approved_change @lighting_008
  Scenario: Start brightness with automatic White
    Given Stage has an available White colour cue
    And no Stage scene is active
    When I select "Full on"
    Then the brightness and White layers are started

  @approved_change @lighting_009
  Scenario: A missing White cue prevents brightness activation
    Given Stage requires an unavailable White colour cue
    When I select "Full on"
    Then "Full on" is not started
    And a diagnostic identifies the unavailable White colour cue

  @baseline @lighting_010
  Scenario: Report an unavailable scene cue
    Given "Full on" refers to an unavailable lighting cue
    And Stage has no base or active scenes
    When I request "Full on"
    Then it is not started
    And a diagnostic identifies the unavailable cue

  @baseline @lighting_011
  Scenario: Stop one scene without stopping its base
    Given "Full on" and the Stage base are active
    When I request that "Full on" stop
    Then "Full on" is stopped
    And the Stage base is left running
    And "Full on" will not be restored after controller recovery

  @baseline @lighting_012
  Scenario: Layer Off stops its scenes and base
    Given "Full on" and the Stage base are active
    When I select Off for Stage
    Then Stage's configured scenes and base are stopped
    And Stage scenes will not be restored after controller recovery
    And other layers are unaffected

  @baseline @lighting_013
  Scenario: All off includes lighting outside the dashboard
    Given lighting is active in several layers
    And an available controller cue is not represented on the dashboard
    When I select "All off"
    Then every available controller cue is requested to stop
    And no scenes will be restored after controller recovery
    And no supply power change is requested

  @baseline @lighting_014
  Scenario: Unknown scenes are rejected
    When an unknown scene is requested
    Then no lighting change is requested
    And a scene-not-found diagnostic is reported

  @approved_change @lighting_015
  Scenario: Unknown layers are rejected
    When an unknown layer is requested to stop
    Then no lighting change is requested
    And an unknown-layer diagnostic is reported

  @approved_change @lighting_016
  Scenario Outline: Recognise supported scene references
    Given "Full on" has identity "stage-full" and lighting cue "Stagebox stage brightness full"
    When a scene request identifies it by "<reference>"
    Then the request selects "Full on"

    Examples:
      | reference  |
      | stage-full |
      | Full on    |
      | Stagebox stage brightness full |

  @approved_change @lighting_017
  Scenario: Resolve cue names without case sensitivity
    Given the controller calls a cue "STAGEBOX STAGE BRIGHTNESS FULL"
    And the configured scene references "Stagebox stage brightness full"
    When that scene is selected
    Then the available cue is requested to start

  @baseline @lighting_018
  Scenario: An unsupported action changes no lighting
    When an unsupported lighting action is requested
    Then no lighting change is requested
    And an unsupported-action diagnostic is reported

  @baseline @lighting_019
  Scenario: An empty request changes no lighting
    When an empty lighting request is submitted
    Then no lighting change is requested

  @approved_change @lighting_020
  Scenario: Reselect an active scene when an exclusive sibling is also running
    Given the controller reports both "Full on" and "Half on" running in Stage
    And a scene is active in Hall
    When I select "Full on" again
    Then "Half on" is stopped without restarting "Full on"
    And only "Full on" is highlighted in Stage
    And other layers are unaffected

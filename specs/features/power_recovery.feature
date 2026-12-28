# Evidence: power_state.js; power_publish.js; plug.test.mjs
# Reviewed baseline: 604688dfb2b1978d0b45deff48269f03f20db4f8 (MQTT PR #39); live installation not yet compared.
@acceptance
Feature: Power recovery preserves intent and safe shutdown
  Recovering contact must use fresh evidence and preserve the requested power state.
  Scenarios describe observable outcomes rather than a transport or application architecture.

  @baseline @power_recovery_001
  Scenario: Sending a request is not output confirmation
    Given a supply is confirmed on
    When it is requested to turn off
    Then its desired output is off
    And its confirmed output remains on until fresh confirmation arrives

  @baseline @power_recovery_002
  Scenario: Fresh matching output completes a transition
    Given a supply is Powering off
    When fresh evidence confirms its output off
    And lighting shutdown sequencing is complete
    Then it is reachable and settled off

  @baseline @power_recovery_003
  Scenario: Unexpected output does not rewrite intent
    Given a supply has desired off
    When fresh evidence confirms output on
    Then desired output remains off
    And the discrepancy is corrected by subsequent power assertion

  @baseline @power_recovery_004
  Scenario: Stale reports cannot reverse a newer confirmed output
    Given a supply has freshly confirmed off
    When older evidence claims it is on
    Then its confirmed output remains off

  @baseline @power_recovery_005
  Scenario: Duplicate reports do not act as fresh confirmation
    Given a supply has an accepted output confirmation
    When the same confirmation is delivered again
    Then it does not extend the period for which contact is considered current

  @baseline @power_recovery_006
  Scenario: Old connection reports cannot override new contact
    Given contact was lost and then re-established with fresh output evidence
    When delayed evidence from the previous contact arrives
    Then the new confirmed output remains authoritative

  @baseline @power_recovery_007
  Scenario: An availability announcement does not prove output
    Given a supply is unreachable
    When it announces availability without fresh output confirmation
    Then it is not treated as confirmed on or off
    And lighting controls remain gated

  @baseline @power_recovery_008
  Scenario: Shared connectivity loss preserves all outputs
    Given several supplies have confirmed outputs and desired states
    When shared communication with them fails
    Then all are unavailable
    And their last confirmed outputs and desired states are preserved

  @baseline @power_recovery_009
  Scenario: Restored communication still needs fresh device evidence
    Given shared communication has recovered after an outage
    When a supply has not yet provided fresh output confirmation
    Then that supply remains unavailable

  @baseline @power_recovery_010
  Scenario: A silent supply becomes unavailable
    Given a supply has a 60-second assertion interval
    When more than 120 seconds pass without fresh output evidence
    Then it becomes unavailable without assuming its output off

  @baseline @power_recovery_011
  Scenario: Heartbeats cannot cut power ahead of lighting shutdown
    Given a reachable lighting supply is desired off
    And lighting stop requests are still waiting to be sent
    When power assertion is due
    Then it does not request that supply off before those stop requests are sent

  @baseline @power_recovery_012
  Scenario: Startup reconciles an unexpectedly powered supply safely
    Given a newly started application desires lighting power off
    And a supply freshly confirms on
    And the controller is ready
    When the desired state is reconciled
    Then all available lighting cues are requested to stop before that supply is requested off

  @baseline @power_recovery_013
  Scenario: Maintain supply while waiting for controller readiness
    Given lighting power is desired off but confirmed on
    And the connected controller's available cues are not known
    When periodic assertion is due
    Then the supply may be requested to stay on while lighting shutdown is arranged
    And desired power remains off

  @baseline @power_recovery_014
  Scenario: Lost readiness postpones shutdown
    Given a lighting shutdown is underway
    When the connected controller loses its available-cue information before the off request
    Then the supply is not requested off until stop requests can be arranged using current cues

  @baseline @power_recovery_015
  Scenario: An interrupted shutdown is safely retried
    Given desired lighting power is off and confirmed power is on
    And an application component restarts before a shutdown request completes
    When control resumes with current controller and supply information
    Then fresh lighting stop requests precede the supply off request
    And the original desired output remains off

  @baseline @power_recovery_016
  Scenario: An older shutdown cannot bypass a replacement shutdown
    Given an interrupted lighting shutdown has been replaced with a new shutdown attempt
    When delayed work from the earlier attempt completes
    Then it cannot request supply off ahead of the newer attempt's lighting stops

  @baseline @power_recovery_017
  Scenario: Recover multiple interrupted supplies independently
    Given two lighting supplies have interrupted shutdown attempts
    When control resumes
    Then each supply is requested off only after its required lighting stop requests

  @baseline @power_recovery_018
  Scenario: Independent loads reconcile without stopping lighting
    Given an independent supply is desired off but confirmed on
    When it is reconciled
    Then it is requested off without changing active lighting

  @baseline @power_recovery_019
  Scenario: Retry on after an outage uses current intent
    Given an unreachable supply's desired state was changed to on by an operator retry
    When fresh contact is re-established
    Then the supply is requested on according to the current desired state
    And an obsolete off request is not replayed

  @baseline @power_recovery_020
  Scenario: An old on request must not replay after reconnection
    Given power was previously requested on and later desired off
    When communication recovers after an outage
    Then the obsolete on request is not replayed

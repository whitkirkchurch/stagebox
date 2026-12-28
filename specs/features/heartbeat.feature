# Evidence: shelly_poll.js; roles/shelly/templates/stagebox-heartbeat.js.j2; shelly.test.mjs
# Reviewed baseline: 604688dfb2b1978d0b45deff48269f03f20db4f8 (MQTT PR #39); live installation not yet compared.
@acceptance
Feature: Periodic power assertion and independent fail-safe
  A powered supply must fail safe when valid assertions stop arriving.
  Scenarios describe observable outcomes rather than a transport or application architecture.

  @baseline @heartbeat_001
  Scenario Outline: Reassert desired output
    Given a reachable independent supply has desired <desired> and confirmed <confirmed>
    When its assertion interval expires
    Then it is requested to be <desired>
    And its confirmed output is not changed merely by that request

    Examples:
      | desired | confirmed |
      | on      | on        |
      | on      | off       |
      | off     | off       |
      | off     | on        |

  @baseline @heartbeat_002
  Scenario: Continue assertions while waiting for confirmation
    Given a reachable supply is Powering on
    When its next assertion interval expires without matching confirmation
    Then its desired on state is reasserted

  @baseline @heartbeat_003
  Scenario: Maintain power while lighting shutdown is incomplete
    Given a lighting supply is desired off and confirmed on
    And its lighting stop requests have not all been sent
    When an assertion is due
    Then an on assertion may maintain the supply
    And no off assertion bypasses lighting shutdown

  @baseline @heartbeat_004
  Scenario: Skip unavailable supplies without forgetting intent
    Given a supply is unavailable with desired on
    When its assertion interval expires
    Then no power action is sent to it
    And its desired output remains on

  @baseline @heartbeat_005
  Scenario: Resume due assertions after fresh contact
    Given a supply became unavailable before an assertion was due
    When contact recovers with fresh output evidence
    Then its due assertion uses its current desired state
    And later assertions follow its configured interval

  @baseline @heartbeat_006
  Scenario: A cold application initially desires off
    Given a configured supply and a newly started application
    When fresh output evidence makes the supply available
    Then the application reconciles that supply towards off

  @baseline @heartbeat_007
  Scenario: Valid on assertion renews the fail-safe deadline
    Given a supply's independent fail-safe is active
    When it receives a valid current on assertion
    Then on is requested
    And the fail-safe deadline is renewed

  @baseline @heartbeat_008
  Scenario: Valid off assertion also renews the deadline
    Given a supply's independent fail-safe is active
    When it receives a valid current off assertion
    Then off is requested
    And the fail-safe deadline is renewed

  @baseline @heartbeat_009
  Scenario: Fail safe after missed assertions
    Given a supply is on with a 60-second expected interval and a five-interval expiry
    When 300 seconds pass without a valid assertion
    Then the supply's local fail-safe requests off on its next check

  @baseline @heartbeat_010
  Scenario: Do not expire before the deadline
    Given a supply is on and received a valid assertion less than the expiry period ago
    When the fail-safe checks the deadline
    Then it does not request off for missed assertions

  @baseline @heartbeat_011
  Scenario: Application failure cannot prevent local off
    Given a supply is on and its independent fail-safe is active
    When the application stops and no valid assertions arrive
    Then the supply is requested off at or after its configured expiry

  @baseline @heartbeat_012
  Scenario: Communication failure cannot prevent local off
    Given a supply is on and its independent fail-safe is active
    When communication is lost and no valid assertions arrive
    Then the supply is requested off at or after its configured expiry

  @baseline @heartbeat_013
  Scenario: Malformed assertions neither switch output nor renew the deadline
    Given a supply is on and close to fail-safe expiry
    When a malformed assertion arrives
    Then it does not change output or renew the deadline
    And the supply still expires on time

  @baseline @heartbeat_014
  Scenario: Obsolete assertions neither switch output nor renew the deadline
    Given a supply has re-established communication and is close to fail-safe expiry
    When an assertion from its earlier communication period arrives
    Then it does not change output or renew the deadline
    And the supply still expires on time

  @baseline @heartbeat_015
  Scenario: Reconnection alone does not renew the deadline
    Given a supply is close to fail-safe expiry
    When communication reconnects without a valid current assertion
    Then it still expires at the original deadline

  @baseline @heartbeat_016
  Scenario: A failed switch reports actual output
    Given a supply is confirmed off
    When an on request fails to change the physical output
    Then the supply still reports off
    And it is not treated as confirmed on

  @baseline @heartbeat_017
  Scenario: An external switch change is observable
    Given a supply is confirmed off
    When its physical output is changed externally to on
    Then fresh evidence reports on rather than its earlier off state

  @baseline @heartbeat_018
  Scenario: Retry local off until it succeeds
    Given the fail-safe deadline has expired with output on
    When an off attempt fails
    Then the independent fail-safe retries while output remains on

  @baseline @heartbeat_019
  Scenario: An expired supply corrects a later external on
    Given the fail-safe has expired and output is confirmed off
    When an external action turns output on without a valid assertion
    Then the local fail-safe requests off again

  @baseline @heartbeat_020
  Scenario: An expired supply already off is left alone
    Given the fail-safe has expired and output is confirmed off
    When subsequent fail-safe checks run
    Then no repeated switch action is requested

  @baseline @heartbeat_021
  Scenario: Use elapsed time even when wall-clock time changes
    Given a supply is on with its independent fail-safe active
    When wall-clock time changes without a new valid assertion
    Then expiry still follows elapsed time since the last valid assertion

  @heartbeat_022
  Scenario: A missed reply enters pre-fail and a current retry reply recovers
    Given a reachable supply has received its controller assertion
    When five seconds pass without its reply
    Then the supply shows Retrying and preserves its confirmed output and intent
    And one assertion is retried without flooding intervening checks
    When the current retry receives a valid reply
    Then the supply is healthy and its power control is available again

  @heartbeat_023
  Scenario: Unrelated reports and retries cannot postpone down detection
    Given a reachable supply has received its controller assertion
    When retries and unrelated reports continue beyond the sixty-second contact limit
    Then the supply is Unreachable without assuming its output is off
    And a late obsolete reply cannot restore health
    When a fresh recovery probe receives a current reply
    Then the supply is healthy and its power control is available again

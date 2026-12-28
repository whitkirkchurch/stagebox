# Evidence: health.js; docs/watchdog.md; docs/operation-modes.md
# Reviewed baseline: 604688dfb2b1978d0b45deff48269f03f20db4f8 (MQTT PR #39); live installation not yet compared.
@acceptance
Feature: Health and independent operating modes
  Health reports availability without confusing intentional power-off with controller failure.
  Scenarios describe observable outcomes rather than a transport or application architecture.

  @baseline @operations_001
  Scenario Outline: Controller health reflects contact
    Given the controller is <contact>
    When application health is checked
    Then controller health is <health>

    Examples:
      | contact      | health    |
      | connected    | healthy   |
      | disconnected | unhealthy |

  @baseline @operations_002
  Scenario: Last message age is diagnostic
    Given controller contact is healthy
    But its last application message was received a long time ago
    When health is inspected
    Then controller health remains healthy
    And the elapsed message age is reported

  @baseline @operations_003
  Scenario: No received message has an unknown age
    Given no controller application message has been received
    When health is inspected
    Then last-message age is reported as unknown

  @baseline @operations_004
  Scenario: Intentional supply off does not fail controller health
    Given controller contact is healthy
    And lighting supplies are intentionally off
    When application health is checked
    Then controller health remains healthy

  @baseline @operations_005
  Scenario: Report each supply's state
    Given named supplies have different desired, confirmed and availability states
    When application health is inspected
    Then each supply's desired output, confirmed output, reachability, transition status and last-seen time are reported

  @baseline @operations_006
  Scenario: No supplies produces no supply health entries
    Given no supply is configured
    When application health is inspected
    Then no supply entries are reported

  @baseline @operations_007
  Scenario: Remote monitoring can be disabled
    Given no remote-monitoring destination is configured
    When monitoring configuration is applied
    Then no remote monitoring ping is scheduled

  @baseline @operations_008
  Scenario: Regular monitoring reports healthy shows on every interval
    Given remote monitoring is enabled
    And panel and controller health both succeed
    When monitoring is due
    Then the configured remote monitor receives an OK body on every scheduled run

  @baseline @operations_009
  Scenario Outline: Remote monitoring reports unhealthy shows
    Given remote monitoring is enabled
    And <failure>
    When monitoring is due
    Then the configured remote monitor receives a newline-delimited list of failed checks

    Examples:
      | failure                          |
      | panel health fails               |
      | controller health fails          |
      | panel and controller health fail |

  @baseline @operations_010
  Scenario: Panel health does not require controller contact
    Given dashboard mode is active and its kiosk and browser are healthy
    But controller contact is lost
    When panel and show health are checked
    Then panel health succeeds and show health fails

  @baseline @operations_011
  Scenario: Programming leaves the dashboard running
    Given dashboard mode is active
    When lighting mode changes to programming
    Then the programming workspace replaces live lighting operation
    And the dashboard service and kiosk remain running
    And idle blanking remains enabled

  @baseline @operations_012
  Scenario: Live lighting does not leave desktop mode
    Given lighting mode is programming and screen mode is desktop
    When lighting mode changes to run
    Then live lighting operation replaces the programming workspace
    And screen mode stays desktop with blanking paused

  @baseline @operations_013
  Scenario: Screen mode does not choose lighting mode
    Given lighting mode is programming
    When screen mode changes between desktop and dashboard
    Then lighting remains in programming mode

  @baseline @operations_014
  Scenario: Deployment does not interrupt an active programming workspace
    Given a programming workspace is active
    When lighting-service deployment configuration is updated
    Then live lighting operation is not automatically restarted

  @baseline @operations_015
  Scenario: Mode command without arguments explains the choices
    When the mode command is invoked without arguments
    Then usage explains independent lighting run or program and screen dashboard or desktop choices

  @operations_016
  Scenario: Health transitions are reported between regular heartbeats
    Given remote monitoring has reported a healthy show
    When controller contact is lost and then restored between scheduled heartbeats
    Then monitoring sends the failure list and OK once each without repeating unchanged health

  @operations_017
  Scenario: Failed health reports recover automatically
    Given remote monitoring has no delivered state and its destination is unavailable
    When a health-change report fails and the destination becomes available again
    Then the next health check retries the current state and then suppresses duplicates

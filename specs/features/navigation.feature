# Evidence: dashboard_boot.js; qlc_overlay.js; starter-flows.json
# Reviewed baseline: 604688dfb2b1978d0b45deff48269f03f20db4f8 (MQTT PR #39); live installation not yet compared.
@acceptance
Feature: Help and lighting availability pages
  Navigation reflects operator choices and changes in lighting availability.
  Scenarios describe observable outcomes rather than a transport or application architecture.

  @baseline @navigation_001
  Scenario: Auxiliary pages are hidden at startup
    Given a valid installation configuration
    When the dashboard starts
    Then Maintenance, PIN entry, Restart confirm, Wake shield and Help are initially hidden

  @baseline @navigation_002
  Scenario: Help does not change lighting or power
    Given lighting is available
    When I select Help
    Then Help is displayed without a lighting or power action

  @baseline @navigation_003
  Scenario: Help remains enabled regardless of controller and power state
    Given the controller is unavailable and lighting power is off
    When the lighting controls are presented
    Then Help remains enabled

  @baseline @navigation_004
  Scenario: Show the configured help QR
    Given a nonblank help URL is configured
    When Help is opened
    Then a QR image encodes that URL

  @baseline @navigation_005
  Scenario: No QR is shown without a help URL
    Given no nonblank help URL is configured
    When Help is opened
    Then no QR image is shown

  @baseline @navigation_006
  Scenario: Return from Help
    Given Help is open
    When I select Back to Home
    Then Home is selected and Help is hidden
    And no lighting or power action is caused by navigation

  @baseline @navigation_007
  Scenario: Controller loss keeps navigation available
    Given Lighting is visible
    When controller contact is lost
    Then Lighting shows an unavailable message
    And Home, Sound and Help remain available
    And the status bar remains available for maintenance access

  @baseline @navigation_008
  Scenario: Use configured unavailable copy
    Given a custom unavailable message is configured
    When lighting availability is refreshed
    Then it displays that message

  @baseline @navigation_009
  Scenario: Controller recovery preserves navigation
    Given the controller was unavailable
    When contact is restored
    Then lighting availability clears without changing pages

  @baseline @navigation_010
  Scenario: An unchanged healthy status does not steal navigation
    Given the controller is already connected and Help is open
    When its healthy connection status is refreshed
    Then Help remains selected

  @approved_change @navigation_011
  Scenario Outline: Status bar reflects the shared health report
    When the controller is <status>
    Then the status bar reads "<summary>"
    And its appearance matches that state

    Examples:
      | status       | summary                                                    |
      | connected    | OK                                                         |
      | disconnected | QLC connection unavailable, Lighting controls unavailable       |

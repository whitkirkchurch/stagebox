@acceptance
Feature: Unified system health
  The status bar, maintenance diagnostics and remote monitor share one report.

  @health_001
  Scenario: The status bar shows all failures and recovers to OK
    Given the dashboard is healthy
    When internet and MQTT connectivity fail
    Then the red status bar lists every failure separated by commas
    When both connections recover
    Then the status bar shows OK in green

  @health_002
  Scenario: Maintenance offers the full check list
    Given Maintenance is open after PIN authorization
    When I open System checks
    Then every health check has a status and last check time
    And I can return to Maintenance

# Evidence: dashboard_config.js; scene_ui_sync.js
# Reviewed baseline: 604688dfb2b1978d0b45deff48269f03f20db4f8 (MQTT PR #39); live installation not yet compared.
@acceptance
Feature: Installation configuration defines available controls
  Installations choose their zones, brightness levels and colours, power supplies, labels and appearance.
  Scenarios describe observable outcomes rather than a transport or application architecture.

  @approved_change @configuration_001
  Scenario: Load a valid configuration
    Given an installation has at least one valid zone with brightness and colour
    When its configuration is applied
    Then the configured zones are available to the operator

  @approved_change @configuration_002
  Scenario Outline: Reject invalid configuration
    Given an otherwise valid installation configuration
    And it contains <problem>
    When it is applied
    Then it is rejected with a diagnostic identifying the problem

    Examples:
      | problem                                |
      | no zones                              |
      | no brightness options                              |
      | a zone without an identity            |
      | a zone without a label                |
      | duplicate zone identities             |
      | an option without an identity            |
      | an option without a label                |
      | duplicate option identities             |
      | an unknown default colour   |
      | a colour with two types              |
      | a zone without a fixture group  |
      | a supply without an identity           |
      | a supply without a label               |
      | two supplies sharing an identity       |
      | two supplies sharing a device address  |
      | a noninteger heartbeat interval        |
      | a heartbeat interval below one second  |

  @baseline @configuration_003
  Scenario: An invalid replacement leaves the working configuration available
    Given a valid configuration has been applied
    When an invalid replacement is proposed
    Then the replacement is rejected
    And the previous configuration remains available

  @approved_change @configuration_004
  Scenario: Zone defaults
    Given a zone omits its default colour
    When the configuration is applied
    Then its default colour is white
    And its generated stop control is labelled "Off"

  @approved_change @configuration_005
  Scenario: Mixer defaults
    Given a mixer omits its default choices
    When the configuration is applied
    Then it uses the standard mixer defaults

  @approved_change @configuration_006
  Scenario: Preserve configured order
    Given zones and brightness levels are listed in a chosen order
    When Lighting is displayed
    Then zones follow that order
    And brightness controls follow ascending brightness with Off first

  @approved_change @configuration_007
  Scenario: Omit a zone
    Given a zone is omitted from configuration
    When Lighting is displayed
    Then that zone and its controls are absent
    And other zones remain available

  @baseline @configuration_008
  Scenario: Apply installation maintenance and supply settings
    Given installation settings specify a maintenance PIN and named supplies
    When the configuration is applied
    Then maintenance uses the configured PIN
    And the configured supplies appear in Power

  @baseline @configuration_009
  Scenario: Supply defaults
    Given a supply omits its lighting role and heartbeat interval
    When the configuration is applied
    Then it gates lighting and is reasserted every 30 seconds

  @baseline @configuration_010
  Scenario: An independent supply can have its own interval
    Given a supply is configured as independent with a 30-second heartbeat interval
    When the configuration is applied
    Then it does not gate lighting
    And its state is reasserted every 30 seconds while reachable

  @baseline @configuration_011
  Scenario: Partial appearance overrides preserve other defaults
    Given the configuration overrides only the Help button colour
    When the dashboard is displayed
    Then Help uses that colour
    And other unspecified appearance settings retain their defaults

  @approved_change @configuration_012
  Scenario: Shared selection appearance overrides
    Given the shared style defines selected and unselected colours
    When it changes between those states
    Then its button uses the corresponding shared colour

  @approved_change @configuration_013
  Scenario: Use configured text
    Given custom zone titles and brightness labels
    When Lighting is displayed
    Then those configured labels are used

  @baseline @configuration_014
  Scenario: Ignore surrounding whitespace in help settings
    Given the help URL and unavailable message have surrounding whitespace
    When those settings are used
    Then surrounding whitespace is removed

  @baseline @configuration_015
  Scenario: Default unavailable text
    Given no nonblank unavailable message is configured
    When lighting becomes unavailable
    Then the standard unavailable message is displayed

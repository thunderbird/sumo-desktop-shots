Feature: Create a contact
  Scenario: Add Jane to the address book
    Given Thunderbird is started with profile temporary
    When I click "Address Book"
    And I click "New Contact"
    And I type "Jane" into "First name"
    And I type "Jane" into "Last name"
    And I click "Save"

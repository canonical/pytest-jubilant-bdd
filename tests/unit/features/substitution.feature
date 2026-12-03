Feature: Substitutions for placeholder values in step content
  Scenario: Juju architecture substitution
    Given I add model 'test' with constraints 'arch=${runtime.juju_architecture}'

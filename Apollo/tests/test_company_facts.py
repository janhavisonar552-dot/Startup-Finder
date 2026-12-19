from apollo_tool.company_facts import parse_company_facts

PAGE = """Acme Robotics
Industries
computer software
Information Technology & Services
Keywords
robotics
warehouse automation
Show all
Number of employees
1,250 employees
Annual revenue
$12.5M
Founded year
2019
Location
Pune, India
Stage
No stage
"""


def test_reads_each_labelled_fact():
    facts = parse_company_facts(PAGE)
    assert facts.employees == "1250"
    assert facts.industries == ["Computer Software", "Information Technology & Services"]
    assert facts.keywords == ["robotics", "warehouse automation"]
    assert facts.revenue == "$12.5M"
    assert facts.founded == "2019"
    assert facts.location == "Pune, India"


def test_placeholder_stage_is_left_blank():
    assert parse_company_facts(PAGE).stage == ""


def test_empty_page_gives_empty_facts():
    facts = parse_company_facts("")
    assert facts.employees == "" and facts.industries == [] and facts.keywords == []

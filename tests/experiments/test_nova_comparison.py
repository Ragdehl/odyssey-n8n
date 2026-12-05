import json

from experiments.semantic_reference_lab.nova_comparison import IDS, prepared


def test_v3_prepares_same_45_frozen_inputs_and_closed_independent_destinations():
    cases = prepared("V3")
    assert list(cases) == IDS
    assert len(cases) == 45
    for item in cases.values():
        request = item["payload"]
        value = json.loads(request["input"])
        schema = request["text"]["format"]["schema"]
        assert value["message"] == item["message"]
        assert schema["properties"]["fact"]["type"] == ["object", "null"]
        assert "properties" in schema["properties"] and "read" in schema["properties"]
        assert "record" not in json.dumps(schema)


def test_facts_and_properties_are_independent_41_write_only_projections():
    facts, props = prepared("Facts"), prepared("Properties")
    assert list(facts) == list(props)
    assert len(facts) == len(props) == 41
    for case in facts:
        fact_input = json.loads(facts[case]["payload"]["input"])
        prop_input = json.loads(props[case]["payload"]["input"])
        assert fact_input["message"] == props[case]["message"]
        assert prop_input["message"] == props[case]["message"]
        assert "note_properties" not in fact_input and "note_properties" not in prop_input
        assert "schema_definitions" not in fact_input
        assert "app_capabilities" not in prop_input
        change_options = props[case]["payload"]["text"]["format"]["schema"]["properties"]["properties"]["items"]["anyOf"]
        assert change_options and all("target_ref" in option["properties"] for option in change_options)

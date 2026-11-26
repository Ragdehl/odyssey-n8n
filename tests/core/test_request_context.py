from odyssey_core.request_context import provider_idempotency_headers, request_context


def test_provider_attempt_keys_carry_request_id_and_unique_stage_ordinal() -> None:
    with request_context("delivery-42"):
        assert provider_idempotency_headers("planner-luna") == {
            "Idempotency-Key": "odyssey-delivery-42-planner-luna-1"
        }
        assert provider_idempotency_headers("planner-sol") == {
            "Idempotency-Key": "odyssey-delivery-42-planner-sol-1"
        }
        assert provider_idempotency_headers("planner-luna") == {
            "Idempotency-Key": "odyssey-delivery-42-planner-luna-2"
        }


def test_provider_attempt_keys_are_absent_without_delivery_context() -> None:
    assert provider_idempotency_headers("planner") == {}

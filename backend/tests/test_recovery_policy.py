from app.services.recovery_policy import recommend_action_ids


def test_communication_packet_loss_has_whitelisted_simulated_recovery():
    assert recommend_action_ids("COMMUNICATION", "COMMUNICATION_PACKET_LOSS") == [
        "COMMUNICATION_RETRY",
        "COMM_REDUNDANT_LINK_SWITCH",
    ]

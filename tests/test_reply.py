

def test_ack_names_the_request_in_the_users_language():
    from app.agent.reply import ack_for
    assert "아이브 리즈 나이" in ack_for("아이브 리즈 나이")
    assert ack_for("아이브 리즈 나이") != ack_for("내일 서울 날씨 알려줘")
    assert "weather in Seoul" in ack_for("weather in Seoul")


def test_search_query_never_drifts_into_a_script_the_user_did_not_write():
    from app.agent.reply import keep_user_script
    assert keep_user_script("Ив Лиза возраст", "아이브 리즈 나이") == "아이브 리즈 나이"
    assert keep_user_script("아이브 리즈 생년월일", "아이브 리즈 나이") == "아이브 리즈 생년월일"
    assert keep_user_script("IVE Liz age", "아이브 리즈 나이") == "IVE Liz age"

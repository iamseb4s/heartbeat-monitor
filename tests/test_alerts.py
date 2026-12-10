import pytest
from unittest.mock import MagicMock, patch
import alerts
import config

@pytest.fixture(autouse=True)
def reset_global_states():
    """Clear global state dictionary before each test execution."""
    alerts.global_states.clear()

def test_check_state_change_transient_failure():
    """Verify that state changes below the threshold do not trigger notifications."""
    service_name = "test_service"
    
    # Initialize as healthy
    alerts.global_states[service_name] = {
        'last_stable_status': 'healthy',
        'transient_status': 'healthy',
        'transient_counter': 0
    }
    
    with patch('alerts.STATUS_CHANGE_THRESHOLD', 3): 
        # First failure: should increment counter but return no action
        action, old_status, _ = alerts.check_state_change(service_name, 'unhealthy', ['healthy'])
        
        assert action is None
        assert alerts.global_states[service_name]['transient_counter'] == 1
        assert alerts.global_states[service_name]['last_stable_status'] == 'healthy' 

def test_check_state_change_confirmed_failure():
    """Verify that state changes reaching the threshold trigger a failure notification."""
    service_name = "test_service"
    
    alerts.global_states[service_name] = {
        'last_stable_status': 'healthy',
        'transient_status': 'healthy',
        'transient_counter': 0
    }
    
    with patch('alerts.STATUS_CHANGE_THRESHOLD', 3):
        # Sequence of failures leading to threshold
        alerts.check_state_change(service_name, 'unhealthy', ['healthy'])
        alerts.check_state_change(service_name, 'unhealthy', ['healthy'])
        action, old_status, _ = alerts.check_state_change(service_name, 'unhealthy', ['healthy'])
        
        assert action == 'NOTIFY_DOWN'
        assert old_status == 'healthy'
        assert alerts.global_states[service_name]['last_stable_status'] == 'unhealthy'
        assert alerts.global_states[service_name]['transient_counter'] == 3

def test_immediate_recovery():
    """Verify that transitioning to an immediate notify status triggers recovery instantly."""
    service_name = "test_service"
    
    alerts.global_states[service_name] = {
        'last_stable_status': 'unhealthy',
        'transient_status': 'unhealthy',
        'transient_counter': 3
    }
    
    with patch('alerts.STATUS_CHANGE_THRESHOLD', 3):
        # Recovery triggered on first success
        action, old_status, _ = alerts.check_state_change(service_name, 'healthy', ['healthy'])
        
        assert action == 'NOTIFY_RECOVERY'
        assert old_status == 'unhealthy'
        assert alerts.global_states[service_name]['last_stable_status'] == 'healthy'


def test_send_notification_telegram_direct():
    """Verify send_notification posts directly to Telegram Bot API (no n8n)."""
    with patch('alerts.TELEGRAM_BOT_TOKEN', "test-token"), \
         patch('alerts.TELEGRAM_CHAT_ID', "12345"), \
         patch('alerts.smart_request') as mock_request:
        alerts.send_notification('api', 'down', 'healthy', extra_info='Connection Error')

        assert mock_request.called
        args, kwargs = mock_request.call_args
        assert args[0] == 'POST'
        assert args[1] == "https://api.telegram.org/bottest-token/sendMessage"
        payload = kwargs.get('json')
        assert payload["chat_id"] == "12345"
        assert payload["parse_mode"] == "Markdown"
        assert "Servicio Caído: api" in payload["text"]


def test_send_notification_no_credentials_noop():
    """Verify send_notification is a no-op when Telegram creds are missing."""
    with patch('alerts.TELEGRAM_BOT_TOKEN', None), \
         patch('alerts.TELEGRAM_CHAT_ID', None), \
         patch('alerts.smart_request') as mock_request:
        alerts.send_notification('api', 'down', 'healthy')
        assert not mock_request.called


def test_four_failures_trigger_telegram():
    """End-to-end debounce: 4 seguidos 'down' -> NOTIFY_DOWN + POST a Telegram."""
    service = "web-e2e"
    with patch('alerts.STATUS_CHANGE_THRESHOLD', 4), \
         patch('alerts.TELEGRAM_BOT_TOKEN', "test-token"), \
         patch('alerts.TELEGRAM_CHAT_ID', "12345"), \
         patch('alerts.smart_request') as mock_request:
        # Primer ciclo inicializa estado en healthy
        action, _, _ = alerts.check_state_change(service, 'healthy', ['healthy'])
        assert action is None

        # 3 fallos: aún sin notificar (debounce)
        for _ in range(3):
            action, _, _ = alerts.check_state_change(service, 'down', ['healthy'], 'Connection Error')
            assert action is None
        assert not mock_request.called

        # 4to fallo: dispara NOTIFY_DOWN y envía a Telegram
        action, old_status, info = alerts.check_state_change(service, 'down', ['healthy'], 'Connection Error')
        assert action == 'NOTIFY_DOWN'
        assert old_status == 'healthy'

        alerts.send_notification(service, 'down', old_status, extra_info=info)

        assert mock_request.called
        args, kwargs = mock_request.call_args
        assert args[1] == "https://api.telegram.org/bottest-token/sendMessage"
        payload = kwargs.get('json')
        assert payload["chat_id"] == "12345"
        assert "Servicio Caído: web-e2e" in payload["text"]
        assert "Connection Error" in payload["text"]

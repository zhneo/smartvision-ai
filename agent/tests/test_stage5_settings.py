"""Настройки этапа 5: роль камеры и экспериментальные действия с товаром."""

from smartvision_agent.settings import AgentSettings
from smartvision_contracts import CameraRole


def _settings(**values) -> AgentSettings:
    return AgentSettings(_env_file=None, **values)


def test_runner_module_imports():
    # Модуль цикла Agent должен импортироваться (ловит ошибки, которые тесты не задевают)
    import smartvision_agent.runner  # noqa: F401


def test_actions_off_by_default():
    s = _settings()
    assert not s.actions_active
    config = s.pipeline_config()
    assert config.detector.model == s.model and config.container_model is None


def test_actions_switch_to_pose_and_containers():
    s = _settings(actions_enabled=True)
    config = s.pipeline_config()
    assert s.actions_active
    assert config.detector.model == "yolo26n-pose.pt"
    assert config.container_model == "yoloe-11s-seg-pf.pt"


def test_actions_only_for_floor_camera():
    s = _settings(actions_enabled=True, camera_role=CameraRole.CHECKOUT)
    assert not s.actions_active
    assert s.pipeline_config().container_model is None

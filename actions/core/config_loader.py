"""
Configuration Loader Module

Provides dynamic, hot-reloadable configuration management.
All settings are configurable - no hardcoded values.
Supports environment variable substitution.

Author: Chatbot Server Team
Version: 1.0.0
"""

import os
import json
import yaml
import logging
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional, Union
from datetime import datetime
from copy import deepcopy
import re

logger = logging.getLogger(__name__)


class ConfigurationError(Exception):
    """Raised when configuration loading or validation fails."""
    pass


class ConfigLoader:
    """
    Dynamic configuration loader with hot-reload support.
    
    Features:
    - Loads YAML and JSON configuration files
    - Environment variable substitution: ${VAR_NAME:default_value}
    - Hot-reload: monitors files for changes
    - Thread-safe access
    - Validation support
    - Default value fallbacks
    
    Usage:
        config = ConfigLoader()
        config.load_all()
        
        # Get nested values with dot notation
        value = config.get("bot.greetings.0")
        
        # Get with default
        timeout = config.get("session.timeout", default=300)
    """
    
    _instance: Optional['ConfigLoader'] = None
    _lock = threading.Lock()
    
    def __new__(cls, *args, **kwargs):
        """Singleton pattern for global config access."""
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance
    
    def __init__(self, config_dir: Optional[str] = None):
        """
        Initialize the configuration loader.
        
        Args:
            config_dir: Path to configuration directory. 
                       Defaults to 'config' in project root.
        """
        if self._initialized:
            return
            
        self._initialized = True
        self._config: Dict[str, Any] = {}
        self._file_timestamps: Dict[str, float] = {}
        self._reload_lock = threading.Lock()
        self._watch_thread: Optional[threading.Thread] = None
        self._stop_watching = threading.Event()
        
        # Determine config directory
        if config_dir:
            self._config_dir = Path(config_dir)
        else:
            # Default: look for 'config' directory relative to this file
            self._config_dir = Path(__file__).parent.parent.parent / "config"
        
        # Create config dir if it doesn't exist
        self._config_dir.mkdir(parents=True, exist_ok=True)
        
        # Configuration file mapping
        self._config_files = {
            "bot": "bot_config.yaml",
            "api": "api_config.yaml", 
            "rules": "handover_rules.json"
        }
        
        logger.info(f"ConfigLoader initialized with config_dir: {self._config_dir}")
    
    def _substitute_env_vars(self, value: Any) -> Any:
        """
        Substitute environment variables in configuration values.
        
        Supports format: ${VAR_NAME:default_value}
        
        Args:
            value: Configuration value (can be string, dict, list)
            
        Returns:
            Value with environment variables substituted
        """
        if isinstance(value, str):
            # Pattern: ${VAR_NAME} or ${VAR_NAME:default}
            pattern = r'\$\{([^}:]+)(?::([^}]*))?\}'
            
            def replace_match(match):
                var_name = match.group(1)
                default = match.group(2) if match.group(2) is not None else ""
                return os.environ.get(var_name, default)
            
            return re.sub(pattern, replace_match, value)
        
        elif isinstance(value, dict):
            return {k: self._substitute_env_vars(v) for k, v in value.items()}
        
        elif isinstance(value, list):
            return [self._substitute_env_vars(item) for item in value]
        
        return value
    
    def _load_yaml(self, filepath: Path) -> Dict[str, Any]:
        """Load a YAML configuration file."""
        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f) or {}
            return self._substitute_env_vars(data)
        except yaml.YAMLError as e:
            raise ConfigurationError(f"Invalid YAML in {filepath}: {e}")
        except FileNotFoundError:
            logger.warning(f"Config file not found: {filepath}")
            return {}
        except Exception as e:
            raise ConfigurationError(f"Error loading {filepath}: {e}")
    
    def _load_json(self, filepath: Path) -> Dict[str, Any]:
        """Load a JSON configuration file."""
        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                data = json.load(f)
            return self._substitute_env_vars(data)
        except json.JSONDecodeError as e:
            raise ConfigurationError(f"Invalid JSON in {filepath}: {e}")
        except FileNotFoundError:
            logger.warning(f"Config file not found: {filepath}")
            return {}
        except Exception as e:
            raise ConfigurationError(f"Error loading {filepath}: {e}")
    
    def _load_file(self, key: str, filename: str) -> None:
        """Load a single configuration file."""
        filepath = self._config_dir / filename
        
        if filename.endswith('.yaml') or filename.endswith('.yml'):
            data = self._load_yaml(filepath)
        elif filename.endswith('.json'):
            data = self._load_json(filepath)
        else:
            raise ConfigurationError(f"Unsupported config format: {filename}")
        
        self._config[key] = data
        
        # Track file modification time
        if filepath.exists():
            self._file_timestamps[str(filepath)] = filepath.stat().st_mtime
        
        logger.debug(f"Loaded config '{key}' from {filepath}")
    
    def load_all(self) -> None:
        """Load all configuration files."""
        with self._reload_lock:
            for key, filename in self._config_files.items():
                try:
                    self._load_file(key, filename)
                except ConfigurationError as e:
                    logger.error(f"Failed to load config '{key}': {e}")
                    # Set empty config to prevent KeyError
                    self._config[key] = {}
        
        logger.info(f"All configurations loaded: {list(self._config.keys())}")
    
    def reload(self, key: Optional[str] = None) -> bool:
        """
        Reload configuration from files.
        
        Args:
            key: Specific config to reload, or None for all
            
        Returns:
            True if reload successful
        """
        try:
            with self._reload_lock:
                if key:
                    if key in self._config_files:
                        self._load_file(key, self._config_files[key])
                        logger.info(f"Reloaded config: {key}")
                else:
                    self.load_all()
                    logger.info("Reloaded all configurations")
            return True
        except Exception as e:
            logger.error(f"Failed to reload config: {e}")
            return False
    
    def get(self, path: str, default: Any = None) -> Any:
        """
        Get a configuration value using dot notation.
        
        Args:
            path: Dot-separated path (e.g., "bot.greetings.0")
            default: Default value if path not found
            
        Returns:
            Configuration value or default
            
        Examples:
            config.get("bot.name")
            config.get("api.conversation_server.base_url")
            config.get("rules.rules.0.name")
        """
        parts = path.split('.')
        value = self._config
        
        try:
            for part in parts:
                if isinstance(value, dict):
                    value = value[part]
                elif isinstance(value, list):
                    value = value[int(part)]
                else:
                    return default
            return value
        except (KeyError, IndexError, ValueError, TypeError):
            return default
    
    def get_section(self, key: str) -> Dict[str, Any]:
        """
        Get an entire configuration section.
        
        Args:
            key: Section key (bot, api, rules)
            
        Returns:
            Configuration section as dictionary
        """
        return deepcopy(self._config.get(key, {}))
    
    def set(self, path: str, value: Any) -> bool:
        """
        Set a configuration value at runtime.
        
        Note: This does NOT persist to file. Use save_section() to persist.
        
        Args:
            path: Dot-separated path
            value: Value to set
            
        Returns:
            True if successful
        """
        parts = path.split('.')
        
        with self._reload_lock:
            target = self._config
            
            for part in parts[:-1]:
                if part not in target:
                    target[part] = {}
                target = target[part]
            
            target[parts[-1]] = value
        
        return True
    
    def save_section(self, key: str) -> bool:
        """
        Save a configuration section to its file.
        
        Args:
            key: Section key to save
            
        Returns:
            True if successful
        """
        if key not in self._config_files:
            logger.error(f"Unknown config section: {key}")
            return False
        
        filename = self._config_files[key]
        filepath = self._config_dir / filename
        
        try:
            with self._reload_lock:
                data = self._config.get(key, {})
                
                if filename.endswith('.json'):
                    with open(filepath, 'w', encoding='utf-8') as f:
                        json.dump(data, f, indent=2, ensure_ascii=False)
                else:
                    with open(filepath, 'w', encoding='utf-8') as f:
                        yaml.dump(data, f, default_flow_style=False, allow_unicode=True)
                
                # Update timestamp
                self._file_timestamps[str(filepath)] = filepath.stat().st_mtime
            
            logger.info(f"Saved config section '{key}' to {filepath}")
            return True
            
        except Exception as e:
            logger.error(f"Failed to save config '{key}': {e}")
            return False
    
    def start_watching(self, interval: float = 5.0) -> None:
        """
        Start watching configuration files for changes.
        
        Args:
            interval: Check interval in seconds
        """
        if self._watch_thread and self._watch_thread.is_alive():
            return
        
        self._stop_watching.clear()
        self._watch_thread = threading.Thread(
            target=self._watch_files,
            args=(interval,),
            daemon=True
        )
        self._watch_thread.start()
        logger.info(f"Started config file watcher (interval: {interval}s)")
    
    def stop_watching(self) -> None:
        """Stop watching configuration files."""
        self._stop_watching.set()
        if self._watch_thread:
            self._watch_thread.join(timeout=2)
        logger.info("Stopped config file watcher")
    
    def _watch_files(self, interval: float) -> None:
        """Background thread to watch for file changes."""
        while not self._stop_watching.is_set():
            try:
                for key, filename in self._config_files.items():
                    filepath = self._config_dir / filename
                    
                    if filepath.exists():
                        current_mtime = filepath.stat().st_mtime
                        stored_mtime = self._file_timestamps.get(str(filepath), 0)
                        
                        if current_mtime > stored_mtime:
                            logger.info(f"Config file changed: {filename}")
                            self._load_file(key, filename)
                            
            except Exception as e:
                logger.error(f"Error in config watcher: {e}")
            
            self._stop_watching.wait(interval)
    
    def validate(self) -> Dict[str, list]:
        """
        Validate all configurations.
        
        Returns:
            Dictionary with validation errors per section
        """
        errors = {}
        
        # Validate bot config
        bot_errors = []
        if not self.get("bot.bot.name"):
            bot_errors.append("Missing bot.bot.name")
        if not self.get("bot.greetings"):
            bot_errors.append("Missing bot.greetings")
        if bot_errors:
            errors["bot"] = bot_errors
        
        # Validate API config
        api_errors = []
        if not self.get("api.conversation_server.base_url"):
            api_errors.append("Missing api.conversation_server.base_url")
        if api_errors:
            errors["api"] = api_errors
        
        # Validate rules
        rules_errors = []
        rules = self.get("rules.rules", [])
        for i, rule in enumerate(rules):
            if not rule.get("id"):
                rules_errors.append(f"Rule {i} missing 'id'")
            if not rule.get("type"):
                rules_errors.append(f"Rule {i} missing 'type'")
        if rules_errors:
            errors["rules"] = rules_errors
        
        return errors
    
    def get_api_endpoint(self, endpoint_key: str) -> Optional[str]:
        """
        Get a full API endpoint URL.
        
        Args:
            endpoint_key: Key like "session_init", "persist_message", etc.
            
        Returns:
            Full URL or None if not configured
        """
        base_url = self.get("api.conversation_server.base_url", "")
        endpoint = self.get(f"api.conversation_server.endpoints.{endpoint_key}", "")
        
        if base_url and endpoint:
            return f"{base_url.rstrip('/')}{endpoint}"
        return None
    
    def get_api_headers(self) -> Dict[str, str]:
        """
        Get API headers for conversation server.
        
        Returns:
            Headers dictionary
        """
        headers = {"Content-Type": "application/json"}
        token = self.get("api.conversation_server.token")
        if token:
            headers["Authorization"] = token
        return headers
    
    def to_dict(self) -> Dict[str, Any]:
        """Return full configuration as dictionary."""
        return deepcopy(self._config)


# Global config instance
_config_instance: Optional[ConfigLoader] = None


def get_config() -> ConfigLoader:
    """
    Get the global configuration instance.
    
    Returns:
        ConfigLoader singleton instance
    """
    global _config_instance
    if _config_instance is None:
        _config_instance = ConfigLoader()
        _config_instance.load_all()
    return _config_instance


def init_config(config_dir: Optional[str] = None, watch: bool = False) -> ConfigLoader:
    """
    Initialize configuration system.
    
    Args:
        config_dir: Custom config directory path
        watch: Whether to watch files for changes
        
    Returns:
        ConfigLoader instance
    """
    global _config_instance
    _config_instance = ConfigLoader(config_dir)
    _config_instance.load_all()
    
    if watch:
        _config_instance.start_watching()
    
    return _config_instance

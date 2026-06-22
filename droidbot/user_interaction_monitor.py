"""
User Interaction Monitor for DroidBot
Detects user touch events and adjusts DroidBot's behavior accordingly
"""
import subprocess
import threading
import time
import logging


class UserInteractionMonitor:
    def __init__(self):
        self.logger = logging.getLogger('UserInteractionMonitor')
        self.last_user_interaction = 0
        self.monitoring = False
        self.monitor_thread = None
        
    def start_monitoring(self):
        """Start monitoring for user interactions in a separate thread"""
        self.monitoring = True
        self.monitor_thread = threading.Thread(target=self._monitor_touch_events)
        self.monitor_thread.daemon = True
        self.monitor_thread.start()
        self.logger.info("Started monitoring for user interactions")
        
    def stop_monitoring(self):
        """Stop monitoring for user interactions"""
        self.monitoring = False
        if self.monitor_thread:
            self.monitor_thread.join(timeout=2)
        self.logger.info("Stopped monitoring for user interactions")
        
    def _monitor_touch_events(self):
        """Monitor touch events using adb shell getevent"""
        try:
            cmd = ['adb', 'shell', 'getevent', '-l']
            process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            
            for line in process.stdout:
                if not self.monitoring:
                    break
                    
                if ('BTN_TOUCH' in line or 
                    'ABS_MT_POSITION' in line or
                    'ABS_X' in line or
                    'ABS_Y' in line or
                    ('EV_KEY' in line and 'KEY_' in line and 'DOWN' in line)):
                    current_time = time.time()
                    if current_time - self.last_user_interaction > 2:
                        if 'KEY_' in line:
                            print("\n⌨️  Manual typing detected - DroidBot paused for manual control")
                        else:
                            print("\n🔄 Manual exploration detected - DroidBot paused for manual control")
                    self.last_user_interaction = current_time
                    if 'KEY_' in line:
                        self.logger.debug("User keyboard input detected")
                    else:
                        self.logger.debug("User touch detected")
                    
        except Exception as e:
            self.logger.error(f"Error monitoring touch events: {e}")
            
    def get_dynamic_interval(self, base_interval=1, user_cooldown=3):
        """
        Get the dynamic interval based on user interaction
        Returns the appropriate sleep time
        """
        if self.last_user_interaction == 0:
            return base_interval
            
        time_since_interaction = time.time() - self.last_user_interaction
        
        if time_since_interaction < user_cooldown:
            remaining_cooldown = user_cooldown - time_since_interaction
            self.logger.debug(f"User interaction detected, waiting {remaining_cooldown:.1f}s")
            return remaining_cooldown
        else:
            return base_interval


user_interaction_monitor = UserInteractionMonitor()
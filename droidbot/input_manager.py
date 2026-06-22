import json
import logging
import subprocess
import time
import os

from .input_event import EventLog
from .user_interaction_monitor import user_interaction_monitor
from .input_policy import UtgBasedInputPolicy, UtgNaiveSearchPolicy, UtgGreedySearchPolicy, \
                         UtgReplayPolicy, \
                         ManualPolicy, TaskPolicy, \
                         POLICY_NAIVE_DFS, POLICY_GREEDY_DFS, \
                         POLICY_NAIVE_BFS, POLICY_GREEDY_BFS, \
                         POLICY_REPLAY, \
                         POLICY_MANUAL, POLICY_MONKEY, POLICY_NONE, POLICY_TASK

DEFAULT_POLICY = POLICY_GREEDY_DFS
DEFAULT_EVENT_INTERVAL = 1
DEFAULT_EVENT_COUNT = 100000000
DEFAULT_TIMEOUT = -1


class UnknownInputException(Exception):
    pass


class InputManager(object):
    """
    This class manages all events to send during app running
    """

    def __init__(self, device, app, task, policy_name, random_input,
                 event_count, event_interval,
                 script_path=None, profiling_method=None, master=None,
                 replay_output=None):
        """
        manage input event sent to the target device
        :param device: instance of Device
        :param app: instance of App
        :param policy_name: policy of generating events, string
        :return:
        """
        self.logger = logging.getLogger('InputEventManager')
        self.enabled = True

        self.device = device
        self.app = app
        self.task = task
        self.policy_name = policy_name
        self.random_input = random_input
        self.events = []
        self.policy = None
        self.script = None
        self.event_count = event_count
        self.event_interval = event_interval
        self.replay_output = replay_output
        self.dynamic_interval = False

        self.monkey = None

        if script_path is not None:
            f = open(script_path, 'r')
            script_dict = json.load(f)
            from .input_script import DroidBotScript
            self.script = DroidBotScript(script_dict)

        self.policy = self.get_input_policy(device, app, master)
        self.profiling_method = profiling_method

    def get_input_policy(self, device, app, master):
        if self.policy_name == POLICY_NONE:
            input_policy = None
        elif self.policy_name == POLICY_MONKEY:
            input_policy = None
        elif self.policy_name in [POLICY_NAIVE_DFS, POLICY_NAIVE_BFS]:
            input_policy = UtgNaiveSearchPolicy(device, app, self.random_input, self.policy_name)
        elif self.policy_name in [POLICY_GREEDY_DFS, POLICY_GREEDY_BFS]:
            input_policy = UtgGreedySearchPolicy(device, app, self.random_input, self.policy_name)
        elif self.policy_name == POLICY_REPLAY:
            input_policy = UtgReplayPolicy(device, app, self.replay_output)
        elif self.policy_name == POLICY_MANUAL:
            input_policy = ManualPolicy(device, app)
        elif self.policy_name == POLICY_TASK:
            input_policy = TaskPolicy(device, app, self.random_input, task=self.task)
        else:
            self.logger.warning("No valid input policy specified. Using policy \"none\".")
            input_policy = None
        if isinstance(input_policy, UtgBasedInputPolicy):
            input_policy.script = self.script
            input_policy.master = master
        return input_policy

    def add_event(self, event):
        """
        add one event to the event list
        :param event: the event to be added, should be subclass of AppEvent
        :return:
        """
        if event is None:
            return
        self.events.append(event)

        event_log = EventLog(self.device, self.app, event, self.profiling_method)
        event_log.start()
        while True:
            if self.dynamic_interval:
                interval = user_interaction_monitor.get_dynamic_interval(
                    base_interval=self.event_interval, 
                    user_cooldown=5
                )
                
                if interval > self.event_interval:
                    sleep_chunk = 0.5
                    elapsed = 0
                    initial_interaction_time = user_interaction_monitor.last_user_interaction
                    last_displayed_time = -1
                    
                    print(f"\n⏱️  Resuming in 5s... (touch to reset)", end='', flush=True)
                    last_displayed_time = 5
                    
                    while elapsed < interval:
                        time.sleep(sleep_chunk)
                        elapsed += sleep_chunk
                        
                        if user_interaction_monitor.last_user_interaction > initial_interaction_time:
                            print(f"\r🔄 Touch detected! Resetting timer to 5s...             ", flush=True)
                            elapsed = 0
                            initial_interaction_time = user_interaction_monitor.last_user_interaction
                            interval = 5
                            last_displayed_time = -1
                            continue
                        
                        remaining = interval - elapsed
                        display_time = int(remaining + 0.5)
                        if display_time != last_displayed_time and display_time > 0:
                            print(f"\r⏱️  Resuming in {display_time}s... (touch to reset)     ", end='', flush=True)
                            last_displayed_time = display_time
                    
                    print(f"\r✅ Resuming exploration...                              ")
                else:
                    time.sleep(interval)
            else:
                time.sleep(self.event_interval)
            if not self.device.pause_sending_event:
                break
        event_log.stop()

    def start(self):
        """
        start sending event
        """
        self.logger.info("start sending events, policy is %s" % self.policy_name)
        
        if os.environ.get('OPENAI_API_KEY'):
            print("\n✅ OpenAI API key detected - GPT-4o features enabled for enhanced analysis")
            print("   - Homepage detection with semantic understanding")
            print("   - Crisis screen identification with context awareness")
        else:
            print("\n⚠️  No OpenAI API key found - Running with keyword-based fallbacks")
            print("   - Homepage detection using position heuristics")
            print("   - Crisis screen identification using keyword matching")
            print("   To enable AI features: export OPENAI_API_KEY='your-key-here'")
        
        if self.policy_name in [POLICY_GREEDY_DFS, POLICY_GREEDY_BFS, POLICY_NAIVE_DFS, POLICY_NAIVE_BFS]:
            self.dynamic_interval = True
            user_interaction_monitor.start_monitoring()
            self.logger.info("Dynamic interval monitoring enabled - DroidBot will pause 5 seconds after detecting user interaction")
            print("\n✅ Manual exploration enabled - You can touch the screen anytime to take control")
            print("   DroidBot will pause when detecting your touches and resume after 5 seconds of inactivity\n")

        try:
            if self.policy is not None:
                self.policy.start(self)
            elif self.policy_name == POLICY_NONE:
                self.device.start_app(self.app)
                if self.event_count == 0:
                    return
                while self.enabled:
                    time.sleep(1)
            elif self.policy_name == POLICY_MONKEY:
                throttle = self.event_interval * 1000
                monkey_cmd = "adb -s %s shell monkey %s --ignore-crashes --ignore-security-exceptions" \
                             " --throttle %d -v %d" % \
                             (self.device.serial,
                              "" if self.app.get_package_name() is None else "-p " + self.app.get_package_name(),
                              throttle,
                              self.event_count)
                self.monkey = subprocess.Popen(monkey_cmd.split(),
                                               stdout=subprocess.PIPE,
                                               stderr=subprocess.PIPE)
                for monkey_out_line in iter(self.monkey.stdout.readline, ''):
                    if not isinstance(monkey_out_line, str):
                        monkey_out_line = monkey_out_line.decode()
                    self.logger.info(monkey_out_line)
                if self.monkey is not None:
                    self.monkey.wait()
        except KeyboardInterrupt:
            pass

        self.stop()
        self.logger.info("Finish sending events")

    def stop(self):
        """
        stop sending event
        """
        if self.monkey:
            if self.monkey.returncode is None:
                self.monkey.terminate()
            self.monkey = None
            pid = self.device.get_app_pid("com.android.commands.monkey")
            if pid is not None:
                self.device.adb.shell("kill -9 %d" % pid)
        
        if self.dynamic_interval:
            user_interaction_monitor.stop_monitoring()
            
        self.enabled = False

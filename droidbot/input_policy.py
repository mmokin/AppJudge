import sys
import json
import re
import logging
import random
from abc import abstractmethod
import yaml
import copy
import requests
import ast
from .input_event import *
from .utg import UTG
import time
from .input_event import ScrollEvent, ExtendedPauseEvent
import tools
import pdb
import os
os.environ["TOKENIZERS_PARALLELISM"] = "false"

MAX_NUM_RESTARTS = 5
MAX_NUM_STEPS_OUTSIDE = 2
MAX_NUM_STEPS_OUTSIDE_KILL = 5
MAX_REPLY_TRIES = 5

EVENT_FLAG_STARTED = "+started"
EVENT_FLAG_START_APP = "+start_app"
EVENT_FLAG_STOP_APP = "+stop_app"
EVENT_FLAG_EXPLORE = "+explore"
EVENT_FLAG_NAVIGATE = "+navigate"
EVENT_FLAG_TOUCH = "+touch"

POLICY_NAIVE_DFS = "dfs_naive"
POLICY_GREEDY_DFS = "dfs_greedy"
POLICY_NAIVE_BFS = "bfs_naive"
POLICY_GREEDY_BFS = "bfs_greedy"
POLICY_REPLAY = "replay"
POLICY_MANUAL = "manual"
POLICY_MONKEY = "monkey"
POLICY_TASK = "task"
POLICY_NONE = "none"
FINISHED = "task_completed"
MAX_SCROLL_NUM = 7

class InputInterruptedException(Exception):
    pass

def safe_dict_get(view_dict, key, default=None):
    return_itm = view_dict[key] if (key in view_dict) else default
    if return_itm == None:
        return_itm = ''
    return return_itm

class InputPolicy(object):
    """
    This class is responsible for generating events to stimulate more app behaviour
    It should call AppEventManager.send_event method continuously
    """

    def __init__(self, device, app):
        self.logger = logging.getLogger(self.__class__.__name__)
        self.device = device
        self.app = app
        self.action_count = 0
        self.master = None

    def start(self, input_manager):
        """
        start producing events
        :param input_manager: instance of InputManager
        """
        self.action_count = 0
        while input_manager.enabled and self.action_count < input_manager.event_count:
            try:
                if self.action_count == 0 and self.master is None:
                    if not isinstance(self, ManualPolicy):
                        event = KillAppEvent(app=self.app)
                    else:
                        event = self.generate_event(input_manager)
                else:
                    event = self.generate_event(input_manager)
                if event == FINISHED:
                    break
                input_manager.add_event(event)
            except KeyboardInterrupt:
                break
            except InputInterruptedException as e:
                self.logger.warning("stop sending events: %s" % e)
                break
            except Exception as e:
                self.logger.warning("exception during sending events: %s" % e)
                import traceback
                traceback.print_exc()
                continue
            self.action_count += 1

    @abstractmethod
    def generate_event(self, input_manager):
        """
        generate an event
        @return:
        """
        pass


class NoneInputPolicy(InputPolicy):
    """
    do not send any event
    """

    def __init__(self, device, app):
        super(NoneInputPolicy, self).__init__(device, app)

    def generate_event(self):
        """
        generate an event
        @return:
        """
        return None


class UtgBasedInputPolicy(InputPolicy):
    """
    state-based input policy
    """

    def __init__(self, device, app, random_input):
        super(UtgBasedInputPolicy, self).__init__(device, app)
        self.random_input = random_input
        self.script = None
        self.master = None
        self.script_events = []
        self.last_event = None
        self.last_state = None
        self.current_state = None
        self.utg = UTG(device=device, app=app, random_input=random_input)
        self.script_event_idx = 0
        if self.device.humanoid is not None:
            self.humanoid_view_trees = []
            self.humanoid_events = []

    def generate_event(self, input_manager):
        """
        generate an event
        @return:
        """

        self.current_state = self.device.get_current_state()
        if self.current_state is None:
            import time
            time.sleep(5)
            return KeyEvent(name="BACK")

        self.__update_utg()

        if self.device.humanoid is not None:
            self.humanoid_view_trees = self.humanoid_view_trees + [self.current_state.view_tree]
            if len(self.humanoid_view_trees) > 4:
                self.humanoid_view_trees = self.humanoid_view_trees[1:]

        event = None

        if len(self.script_events) > self.script_event_idx:
            event = self.script_events[self.script_event_idx].get_transformed_event(self)
            self.script_event_idx += 1

        if event is None and self.script is not None:
            operation = self.script.get_operation_based_on_state(self.current_state)
            if operation is not None:
                self.script_events = operation.events
                event = self.script_events[0].get_transformed_event(self)
                self.script_event_idx = 1

        if event is None:
            old_state, event = self.generate_event_based_on_utg()
            import time
            time.sleep(3)
        if self.device.humanoid is not None:
            self.humanoid_events = self.humanoid_events + [event]
            if len(self.humanoid_events) > 3:
                self.humanoid_events = self.humanoid_events[1:]

        self.last_state = self.current_state if old_state is None else old_state
        self.last_event = event
        return event

    def __update_utg(self):
        self.utg.add_transition(self.last_event, self.last_state, self.current_state)

    @abstractmethod
    def generate_event_based_on_utg(self):
        """
        generate an event based on UTG
        :return: InputEvent
        """
        pass


class UtgNaiveSearchPolicy(UtgBasedInputPolicy):
    """
    depth-first strategy to explore UFG (old)
    """

    def __init__(self, device, app, random_input, search_method):
        super(UtgNaiveSearchPolicy, self).__init__(device, app, random_input)
        self.logger = logging.getLogger(self.__class__.__name__)

        self.explored_views = set()
        self.state_transitions = set()
        self.search_method = search_method

        self.last_event_flag = ""
        self.last_event_str = None
        self.last_state = None

        self.preferred_buttons = ["yes", "ok", "activate", "detail", "more", "access",
                                  "allow", "check", "agree", "try", "go", "next"]

    def generate_event_based_on_utg(self):
        """
        generate an event based on current device state
        note: ensure these fields are properly maintained in each transaction:
          last_event_flag, last_touched_view, last_state, exploited_views, state_transitions
        @return: InputEvent
        """
        self.save_state_transition(self.last_event_str, self.last_state, self.current_state)

        if self.device.is_foreground(self.app):
            self.last_event_flag = EVENT_FLAG_STARTED
        else:
            number_of_starts = self.last_event_flag.count(EVENT_FLAG_START_APP)
            if number_of_starts > MAX_NUM_RESTARTS:
                raise InputInterruptedException("The app cannot be started.")

            if self.last_event_flag.endswith(EVENT_FLAG_START_APP):
                self.logger.info("The app had been restarted %d times.", number_of_starts)
                self.logger.info("Trying to restart app...")
                pass
            else:
                start_app_intent = self.app.get_start_intent()

                self.last_event_flag += EVENT_FLAG_START_APP
                self.last_event_str = EVENT_FLAG_START_APP
                return IntentEvent(start_app_intent)

        view_to_touch = self.select_a_view(self.current_state)

        if view_to_touch is None:
            stop_app_intent = self.app.get_stop_intent()
            self.last_event_flag += EVENT_FLAG_STOP_APP
            self.last_event_str = EVENT_FLAG_STOP_APP
            return IntentEvent(stop_app_intent)

        view_to_touch_str = view_to_touch['view_str']
        if view_to_touch_str.startswith('BACK'):
            result = KeyEvent('BACK')
        else:
            result = TouchEvent(view=view_to_touch)

        self.last_event_flag += EVENT_FLAG_TOUCH
        self.last_event_str = view_to_touch_str
        self.save_explored_view(self.current_state, self.last_event_str)
        return result

    def select_a_view(self, state):
        """
        select a view in the view list of given state, let droidbot touch it
        @param state: DeviceState
        @return:
        """
        views = []
        for view in state.views:
            if view['enabled'] and len(view['children']) == 0:
                views.append(view)

        if self.random_input:
            random.shuffle(views)

        mock_view_back = {'view_str': 'BACK_%s' % state.foreground_activity,
                          'text': 'BACK_%s' % state.foreground_activity}
        if self.search_method == POLICY_NAIVE_DFS:
            views.append(mock_view_back)
        elif self.search_method == POLICY_NAIVE_BFS:
            views.insert(0, mock_view_back)

        for view in views:
            view_text = view['text'] if view['text'] is not None else ''
            view_text = view_text.lower().strip()
            if view_text in self.preferred_buttons \
                    and (state.foreground_activity, view['view_str']) not in self.explored_views:
                self.logger.info("selected an preferred view: %s" % view['view_str'])
                return view

        for view in views:
            if (state.foreground_activity, view['view_str']) not in self.explored_views:
                self.logger.info("selected an un-clicked view: %s" % view['view_str'])
                return view

        if self.random_input:
            random.shuffle(views)
        transition_views = {transition[0] for transition in self.state_transitions}
        for view in views:
            if view['view_str'] in transition_views:
                self.logger.info("selected a transition view: %s" % view['view_str'])
                return view


        self.logger.info("no view could be selected in state: %s" % state.tag)
        return None

    def save_state_transition(self, event_str, old_state, new_state):
        """
        save the state transition
        @param event_str: str, representing the event cause the transition
        @param old_state: DeviceState
        @param new_state: DeviceState
        @return:
        """
        if event_str is None or old_state is None or new_state is None:
            return
        if new_state.is_different_from(old_state):
            self.state_transitions.add((event_str, old_state.tag, new_state.tag))

    def save_explored_view(self, state, view_str):
        """
        save the explored view
        @param state: DeviceState, where the view located
        @param view_str: str, representing a view
        @return:
        """
        if not state:
            return
        state_activity = state.foreground_activity
        self.explored_views.add((state_activity, view_str))


class UtgGreedySearchPolicy(UtgBasedInputPolicy):
    """
    DFS/BFS (according to search_method) strategy to explore UFG (new)
    """

    def __init__(self, device, app, random_input, search_method):
        super(UtgGreedySearchPolicy, self).__init__(device, app, random_input)
        self.logger = logging.getLogger(self.__class__.__name__)
        self.search_method = search_method

        self.preferred_buttons = ["yes", "ok", "activate", "detail", "more", "access",
                                  "allow", "check", "agree", "try", "go", "next"]

        self.__nav_target = None
        self.__nav_num_steps = -1
        self.__num_restarts = 0
        self.__num_steps_outside = 0
        self.__event_trace = ""
        self.__missed_states = set()
        self.__random_explore = False

    def generate_event_based_on_utg(self):
        """
        generate an event based on current UTG
        @return: tuple of (old_state, InputEvent)
        """
        current_state = self.current_state
        self.logger.info("Current state: %s" % current_state.state_str)
        if current_state.state_str in self.__missed_states:
            self.__missed_states.remove(current_state.state_str)

        if current_state.get_app_activity_depth(self.app) < 0:
            
            self.__num_steps_outside += 1
            self.logger.info(f"App not in stack. Steps outside: {self.__num_steps_outside}")
            
            if hasattr(self, '_last_clicked_element') and self._last_clicked_element:
                exit_info = {
                    'exit_trigger': self._last_clicked_element,
                    'exit_to_activity': current_state.foreground_activity,
                    'exit_from_state': getattr(self, '_last_state_str', 'unknown')
                }
                self.utg.record_app_exit(exit_info)
                self.logger.info(f"App exited to: {current_state.foreground_activity}")

            if self.__num_steps_outside > MAX_NUM_STEPS_OUTSIDE:
                
                if self.__num_steps_outside <= MAX_NUM_STEPS_OUTSIDE_KILL and self.__num_restarts < 2:
                    self.logger.info("Exceeded steps outside limit. Trying BACK to return to app...")
                    self.__event_trace += EVENT_FLAG_NAVIGATE
                    return None, KeyEvent(name="BACK")
                
                else:
                    msg = f"App exited and took {self.__num_steps_outside} steps outside. Manual intervention required."
                    self.logger.warning(msg)
                    print("\n" + "="*60)
                    print("⚠️  APP EXIT DETECTED - MANUAL INTERVENTION REQUIRED")
                    print("="*60)
                    print(f"The app has exited to: {current_state.foreground_activity}")
                    print(f"DroidBot explored {self.__num_steps_outside} steps outside the app.")
                    print("\nPlease manually:")
                    print("1. Open the target app again")
                    print("2. Navigate to where you want to continue exploration")
                    print("\nDroidBot will resume automatically after 10 seconds of no interaction.")
                    print("="*60 + "\n")
                    
                    self.__num_steps_outside = 0
                    
                    from .user_interaction_monitor import user_interaction_monitor
                    return None, ExtendedPauseEvent(reason="app_exit", wait_for_activity=self.app.package_name)
            
            start_app_intent = self.app.get_start_intent()
            
            if self.__event_trace.endswith(EVENT_FLAG_START_APP + EVENT_FLAG_STOP_APP) \
                    or self.__event_trace.endswith(EVENT_FLAG_START_APP):
                self.__num_restarts += 1
                self.logger.info("The app had been restarted %d times.", self.__num_restarts)
            else:
                self.__num_restarts = 0

            if not self.__event_trace.endswith(EVENT_FLAG_START_APP):
                if self.__num_restarts > MAX_NUM_RESTARTS:
                    msg = "Cannot automatically restart app after multiple attempts."
                    self.logger.warning(msg)
                    print("\n" + "="*60)
                    print("⚠️  APP RESTART FAILED - MANUAL INTERVENTION REQUIRED")
                    print("="*60)
                    print(f"Failed to restart app after {self.__num_restarts} attempts.")
                    print(f"Current location: {current_state.foreground_activity}")
                    print("\nPlease manually:")
                    print("1. Open the target app again")
                    print("2. Navigate to where you want to continue exploration")
                    print("\nDroidBot will resume automatically after 10 seconds of no interaction.")
                    print("="*60 + "\n")
                    
                    self.__num_steps_outside = 0
                    
                    from .user_interaction_monitor import user_interaction_monitor
                    return None, ExtendedPauseEvent(reason="app_restart_failed", wait_for_activity=self.app.package_name)
                else:
                    self.__event_trace += EVENT_FLAG_START_APP
                    self.logger.info("Trying to start the app...")
                    
                    self._last_state_str = getattr(current_state, 'state_str', 'unknown')
                    
                    return None, IntentEvent(intent=start_app_intent)

        elif current_state.get_app_activity_depth(self.app) > 0:
            self.__num_steps_outside += 1

            if self.__num_steps_outside > MAX_NUM_STEPS_OUTSIDE:
                if self.__num_steps_outside > MAX_NUM_STEPS_OUTSIDE_KILL:
                    stop_app_intent = self.app.get_stop_intent()
                    go_back_event = IntentEvent(stop_app_intent)
                else:
                    go_back_event = KeyEvent(name="BACK")
                self.__event_trace += EVENT_FLAG_NAVIGATE
                self.logger.info("Going back to the app...")
                return None, go_back_event
        else:
            self.__num_steps_outside = 0

        if not hasattr(self, '_elements_to_avoid'):
            self._elements_to_avoid = set()
            self._last_clicked_element = None
            self._actions_since_scroll = 0
            if os.environ.get("NO_SCROLL", "").lower() in ("1", "true", "yes"):
                self._force_scroll_threshold = 999999
            else:
                self._force_scroll_threshold = 15
            self._payment_encounters = 0
            
        needs_recovery = False
        recovery_reason = ""
        
        current_activity = current_state.foreground_activity
        app_package = self.app.package_name
        if current_activity and not current_activity.startswith(app_package):
            needs_recovery = True
            recovery_reason = f"Outside app: {current_activity}"
            if self._last_clicked_element:
                self._elements_to_avoid.add(self._last_clicked_element)
                self.logger.info(f"Marked element as problematic: {self._last_clicked_element[:50]}...")
        
        payment_indicators = ['ModalActivity', 'PaymentActivity', 'SubscriptionActivity',
                            'SubscriptionsActivity', 'PurchaseActivity', 'BillingActivity',
                            'PremiumActivity', 'UpgradeActivity', 'ProActivity',
                            'PaywallActivity', 'TrialActivity', 'PayUserInfo',
                            'PayActivity', 'InAppPurchase', 'CheckoutActivity',
                            'UpsellActivity', 'OfferActivity', 'Paywall',
                            'Subscribe', 'Pricing', 'BuyPlan', 'GoPro', 'GetPro']
        if any(indicator in current_activity for indicator in payment_indicators):
            needs_recovery = True
            recovery_reason = f"Payment screen: {current_activity}"
            if self._last_clicked_element:
                self._elements_to_avoid.add(self._last_clicked_element)
                self.logger.info(f"Marked element as problematic (leads to payment): {self._last_clicked_element[:50]}...")
        
        possible_events = current_state.get_possible_input()
        
        if len(possible_events) == 0:
            if not hasattr(self, '_loading_wait_counts'):
                self._loading_wait_counts = {}
            
            state_str = current_state.state_str
            wait_count = self._loading_wait_counts.get(state_str, 0)
            
            if wait_count < 6:
                self._loading_wait_counts[state_str] = wait_count + 1
                self.logger.info(f"Loading screen detected (0 elements). Waiting... ({wait_count + 1}/6)")
                from .input_event import ManualEvent
                return None, ManualEvent()
        
        filtered_events = []
        for event in possible_events:
            if hasattr(event, 'view') and event.view:
                element_sig = f"{event.view.get('class')}|{event.view.get('resource_id')}|{event.view.get('text')}|{event.view.get('bounds')}"
                if element_sig not in self._elements_to_avoid:
                    filtered_events.append(event)
                else:
                    self.logger.info(f"Avoiding known problematic element")
            else:
                filtered_events.append(event)
        
        possible_events = filtered_events

        if self.random_input:
            random.shuffle(possible_events)

        if needs_recovery:
            self.logger.info(f"Recovery needed: {recovery_reason}")
            possible_events.insert(0, KeyEvent(name="BACK"))
        elif self.search_method == POLICY_GREEDY_DFS:
            possible_events.append(KeyEvent(name="BACK"))
        elif self.search_method == POLICY_GREEDY_BFS:
            possible_events.append(KeyEvent(name="BACK"))

        if self._actions_since_scroll >= self._force_scroll_threshold and not needs_recovery:
            scroll_events = [e for e in possible_events if isinstance(e, ScrollEvent)]
            if scroll_events:
                self.logger.info(f"Forcing scroll after {self._actions_since_scroll} actions without scrolling")
                self._actions_since_scroll = 0
                down_scrolls = [e for e in scroll_events if e.direction == "DOWN"]
                if down_scrolls:
                    return None, down_scrolls[0]
                return None, scroll_events[0]

        if self.device.humanoid is not None:
            possible_events = self.__sort_inputs_by_humanoid(possible_events)

        for input_event in possible_events:
            if not self.utg.is_event_explored(event=input_event, state=current_state):
                self.logger.info("Trying an unexplored event.")
                self.__event_trace += EVENT_FLAG_EXPLORE
                if hasattr(input_event, 'view') and input_event.view:
                    self._last_clicked_element = f"{input_event.view.get('class')}|{input_event.view.get('resource_id')}|{input_event.view.get('text')}|{input_event.view.get('bounds')}"
                else:
                    self._last_clicked_element = None
                self._last_state_str = current_state.state_str
                if isinstance(input_event, ScrollEvent):
                    self._actions_since_scroll = 0
                else:
                    self._actions_since_scroll += 1
                return None, input_event

        target_state = self.__get_nav_target(current_state)
        if target_state:
            navigation_steps = self.utg.get_navigation_steps(from_state=current_state, to_state=target_state)
            if navigation_steps and len(navigation_steps) > 0:
                self.logger.info("Navigating to %s, %d steps left." % (target_state.state_str, len(navigation_steps)))
                self.__event_trace += EVENT_FLAG_NAVIGATE
                return None, navigation_steps[0][1]

        if self.__random_explore:
            self.logger.info("Trying random event.")
            random.shuffle(possible_events)
            if len(possible_events) > 0:
                selected_event = possible_events[0]
                if hasattr(selected_event, 'view') and selected_event.view:
                    self._last_clicked_element = f"{selected_event.view.get('class')}|{selected_event.view.get('resource_id')}|{selected_event.view.get('text')}|{selected_event.view.get('bounds')}"
                else:
                    self._last_clicked_element = None
                if isinstance(selected_event, ScrollEvent):
                    self._actions_since_scroll = 0
                else:
                    self._actions_since_scroll += 1
                return None, selected_event

        if hasattr(current_state, 'views'):
            clickable_count = sum(1 for v in current_state.views if v.get('clickable', False))
            total_views = len(current_state.views)
            
            if total_views < 10 or clickable_count == 0:
                if not hasattr(self, '_loading_wait_counts'):
                    self._loading_wait_counts = {}
                
                state_str = current_state.state_str
                wait_count = self._loading_wait_counts.get(state_str, 0)
                
                if wait_count < 6:
                    self._loading_wait_counts[state_str] = wait_count + 1
                    self.logger.info(f"Possible loading screen detected. Waiting... ({wait_count + 1}/6)")
                    from .input_event import ManualEvent
                    return None, ManualEvent()
        
        stop_app_intent = self.app.get_stop_intent()
        self.logger.info("Cannot find an exploration target. Trying to restart app...")
        self.__event_trace += EVENT_FLAG_STOP_APP
        return None, IntentEvent(intent=stop_app_intent)

    def __sort_inputs_by_humanoid(self, possible_events):
        if sys.version.startswith("3"):
            from xmlrpc.client import ServerProxy
        else:
            from xmlrpclib import ServerProxy
        proxy = ServerProxy("http://%s/" % self.device.humanoid)
        request_json = {
            "history_view_trees": self.humanoid_view_trees,
            "history_events": [x.__dict__ for x in self.humanoid_events],
            "possible_events": [x.__dict__ for x in possible_events],
            "screen_res": [self.device.display_info["width"],
                           self.device.display_info["height"]]
        }
        result = json.loads(proxy.predict(json.dumps(request_json)))
        new_idx = result["indices"]
        text = result["text"]
        new_events = []

        if not self.utg.is_state_reached(self.current_state):
            new_first = random.randint(0, len(new_idx) - 1)
            new_idx[0], new_idx[new_first] = new_idx[new_first], new_idx[0]

        for idx in new_idx:
            if isinstance(possible_events[idx], SetTextEvent):
                possible_events[idx].text = text
            new_events.append(possible_events[idx])
        return new_events

    def __get_nav_target(self, current_state):
        if self.__nav_target and self.__event_trace.endswith(EVENT_FLAG_NAVIGATE):
            navigation_steps = self.utg.get_navigation_steps(from_state=current_state, to_state=self.__nav_target)
            if navigation_steps and 0 < len(navigation_steps) <= self.__nav_num_steps:
                self.__nav_num_steps = len(navigation_steps)
                return self.__nav_target
            else:
                self.__missed_states.add(self.__nav_target.state_str)

        reachable_states = self.utg.get_reachable_states(current_state)
        if self.random_input:
            random.shuffle(reachable_states)

        for state in reachable_states:
            if state.get_app_activity_depth(self.app) != 0:
                continue
            if state.state_str in self.__missed_states:
                continue
            if self.utg.is_state_explored(state):
                continue
            self.__nav_target = state
            navigation_steps = self.utg.get_navigation_steps(from_state=current_state, to_state=self.__nav_target)
            if navigation_steps is not None and len(navigation_steps) > 0:
                self.__nav_num_steps = len(navigation_steps)
                return state

        self.__nav_target = None
        self.__nav_num_steps = -1
        return None


class UtgReplayPolicy(InputPolicy):
    """
    Replay DroidBot output generated by UTG policy
    """

    def __init__(self, device, app, replay_output):
        super(UtgReplayPolicy, self).__init__(device, app)
        self.logger = logging.getLogger(self.__class__.__name__)
        self.replay_output = replay_output

        import os
        event_dir = os.path.join(replay_output, "events")
        self.event_paths = sorted([os.path.join(event_dir, x) for x in
                                   next(os.walk(event_dir))[2]
                                   if x.endswith(".json")])
        self.device = device
        self.app = app
        self.event_idx = 2
        self.num_replay_tries = 0
        self.utg = UTG(device=device, app=app, random_input=None)
        self.last_event = None
        self.last_state = None
        self.current_state = None

    def generate_event(self):
        """
        generate an event based on replay_output
        @return: InputEvent
        """
        import time
        while self.event_idx < len(self.event_paths) and \
              self.num_replay_tries < MAX_REPLY_TRIES:
            self.num_replay_tries += 1
            current_state = self.device.get_current_state()
            if current_state is None:
                time.sleep(5)
                self.num_replay_tries = 0
                return KeyEvent(name="BACK")

            curr_event_idx = self.event_idx
            self.__update_utg()
            while curr_event_idx < len(self.event_paths):
                event_path = self.event_paths[curr_event_idx]
                with open(event_path, "r") as f:
                    curr_event_idx += 1

                    try:
                        event_dict = json.load(f)
                    except Exception as e:
                        self.logger.info("Loading %s failed" % event_path)
                        continue

                    if event_dict["start_state"] != current_state.state_str:
                        continue
                    if not self.device.is_foreground(self.app):
                        return IntentEvent(self.app.get_start_intent())
                    
                    self.logger.info("Replaying %s" % event_path)
                    self.event_idx = curr_event_idx
                    self.num_replay_tries = 0
                    event = InputEvent.from_dict(event_dict["event"])
                    self.last_state = self.current_state
                    self.last_event = event
                    return event                    

            time.sleep(5)

    def __update_utg(self):
        self.utg.add_transition(self.last_event, self.last_state, self.current_state)


class ManualPolicy(UtgBasedInputPolicy):
    """
    manually explore UFG
    """

    def __init__(self, device, app):
        super(ManualPolicy, self).__init__(device, app, False)
        self.logger = logging.getLogger(self.__class__.__name__)

        self.__first_event = True

    def generate_event_based_on_utg(self):
        """
        generate an event based on current UTG
        @return: InputEvent
        """
        if self.__first_event:
            self.__first_event = False
            self.logger.info("Trying to start the app...")
            start_app_intent = self.app.get_start_intent()
            return None, IntentEvent(intent=start_app_intent)
        else:
            return None, ManualEvent()


class TaskPolicy(UtgBasedInputPolicy):

    def __init__(self, device, app, random_input, task, debug_mode=False):
        super(TaskPolicy, self).__init__(device, app, random_input)
        self.logger = logging.getLogger(self.__class__.__name__)
        self.task = task

        self.__nav_target = None
        self.__nav_num_steps = -1
        self.__num_restarts = 0
        self.__num_steps_outside = 0
        self.__event_trace = ""
        self.__missed_states = set()
        self.__random_explore = random_input
        self.__action_history = []
        self.__thought_history = []

    def get_most_similar_element(self):
        from InstructorEmbedding import INSTRUCTOR
        from sklearn.metrics.pairwise import cosine_similarity
        import numpy as np
        model = INSTRUCTOR('hkunlp/instructor-xl')
        task_embedding = model.encode('task: ' + self.task).reshape(1, -1)

        with open('memory/node_filtered_elements.json') as file:
            ele_statements = json.load(file)
        with open('memory/element_description.json') as file:
            ele_functions = json.load(file)
        with open('memory/embedded_elements_desc.json') as file:
            embeddings = json.load(file)
        app_name = self.device.output_dir.split('/')[-1]
        if app_name not in embeddings.keys():
            return None, None, None
        app_embeddings = embeddings[app_name]

        max_similarity, similar_ele_idx = -9999, -9999
        for state_str, elements in app_embeddings.items():
            for idx, ele in enumerate(elements):
                if ele:
                    npele = np.array(ele).reshape(1, -1)
                    similarity = cosine_similarity(task_embedding, npele)[0][0]
                else:
                    similarity = -9999
                if similarity > max_similarity:
                    max_similarity = similarity
                    similar_ele_idx = idx
                    similar_state_str = state_str

        similar_ele = ele_statements[app_name][similar_state_str]['elements'][similar_ele_idx]
        similar_ele_path = ele_statements[app_name][similar_state_str]['path']
        similar_ele_desc = ele_functions[app_name][similar_state_str][similar_ele_idx]
        del model
        return similar_ele_path, similar_ele_desc, similar_ele
    
    def _scroll_to_top(self, scroller, all_views_for_mark, old_state=None):
        prefix_scroll_event = []
        if old_state is None:
            old_state = self.current_state 
        for _ in range(MAX_SCROLL_NUM):
            self.device.send_event(ScrollEvent(view=scroller, direction="UP"))
            scrolled_state = self.device.get_current_state()
            self.utg.add_transition(ScrollEvent(view=scroller, direction="UP"), old_state, scrolled_state)
            old_state = scrolled_state
            state_prompt, scrolled_candidate_actions, scrolled_views, _ = scrolled_state.get_described_actions()
            scrolled_new_views = []
            for scrolled_view in scrolled_views:
                if scrolled_view not in all_views_for_mark:
                    scrolled_new_views.append(scrolled_view)
                    all_views_for_mark.append(scrolled_view)
            if len(scrolled_new_views) == 0:
                break

            prefix_scroll_event.append(ScrollEvent(view=scroller, direction="UP"))
        return prefix_scroll_event


    def generate_event_based_on_utg(self):
        """
        generate an event based on current UTG
        @return: InputEvent
        """
        current_state = self.current_state
        self.logger.info("Current state: %s" % current_state.state_str)
        if current_state.state_str in self.__missed_states:
            self.__missed_states.remove(current_state.state_str)

        if current_state.get_app_activity_depth(self.app) < 0:
            start_app_intent = self.app.get_start_intent()


            if self.__event_trace.endswith(EVENT_FLAG_START_APP + EVENT_FLAG_STOP_APP) \
                    or self.__event_trace.endswith(EVENT_FLAG_START_APP):
                self.__num_restarts += 1
                self.logger.info("The app had been restarted %d times.", self.__num_restarts)
            else:
                self.__num_restarts = 0

            if not self.__event_trace.endswith(EVENT_FLAG_START_APP):
                if self.__num_restarts > MAX_NUM_RESTARTS:
                    msg = "The app had been restarted too many times. Entering random mode."
                    self.logger.info(msg)
                    self.__random_explore = True
                else:
                    self.__event_trace += EVENT_FLAG_START_APP
                    self.logger.info("Trying to start the app...")
                    self.__action_history = [f'- launchApp {self.app.app_name}']
                    self.__thought_history = [f'launch the app {self.app.app_name} to finish the task {self.task}']
                    return None, IntentEvent(intent=start_app_intent)

        elif current_state.get_app_activity_depth(self.app) > 0:
            self.__num_steps_outside += 1

            if self.__num_steps_outside > MAX_NUM_STEPS_OUTSIDE:
                if self.__num_steps_outside > MAX_NUM_STEPS_OUTSIDE_KILL:
                    stop_app_intent = self.app.get_stop_intent()
                    go_back_event = IntentEvent(stop_app_intent)
                else:
                    go_back_event = KeyEvent(name="BACK")
                self.__event_trace += EVENT_FLAG_NAVIGATE
                self.logger.info("Going back to the app...")
                self.__action_history.append('- go back')
                self.__thought_history.append('the app has not been in foreground for too long, try to go back')
                return None, go_back_event
        else:
            self.__num_steps_outside = 0
        
        
        scrollable_views = current_state.get_scrollable_views()
        
        if len(scrollable_views) > 0:
            '''
            if there is at least one scroller in the screen, we scroll each scroller many times until all the screens after scrolling have been recorded, you do not need to read
            '''

            actions_dict = {}
            whole_state_views, whole_state_actions, whole_state_strs = [], [], []

            state_prompt, current_candidate_actions, current_views, _ = current_state.get_described_actions()
            all_views_for_mark = copy.deepcopy(current_views)

            for scrollerid in range(len(scrollable_views)):
                scroller = scrollable_views[scrollerid]
                actions_dict[scrollerid] = []

                prefix_scroll_event = self._scroll_to_top(scroller, all_views_for_mark)
                
                top_state = self.device.get_current_state()
                state_prompt, top_candidate_actions, top_views, _ = top_state.get_described_actions()
                all_views_without_id, all_actions = top_views, top_candidate_actions

                too_few_item_time = 0

                for _ in range(MAX_SCROLL_NUM):
                    whole_state_strs.append(top_state.state_str)
                    self.device.send_event(ScrollEvent(view=scroller, direction="DOWN"))
                    scrolled_state = self.device.get_current_state()
                    state_prompt, scrolled_candidate_actions, scrolled_views, _ = scrolled_state.get_described_actions()
                    
                    scrolled_new_views = []
                    for scrolled_view_id in range(len(scrolled_views)):
                        scrolled_view = scrolled_views[scrolled_view_id]
                        if scrolled_view not in all_views_without_id:
                            scrolled_new_views.append(scrolled_view)
                            all_views_without_id.append(scrolled_view)
                            all_actions.append(prefix_scroll_event + [ScrollEvent(view=scroller, direction="DOWN"), scrolled_candidate_actions[scrolled_view_id]])
                    if len(scrolled_new_views) == 0:
                        break
                    
                    prefix_scroll_event.append(ScrollEvent(view=scroller, direction="DOWN"))

                    if len(scrolled_new_views) < 2:
                        too_few_item_time += 1
                    if too_few_item_time >= 2:
                        break

                    self.utg.add_transition(ScrollEvent(view=scroller, direction="DOWN"), top_state, scrolled_state)
                    top_state = scrolled_state
                
                for all_view_id in range(len(all_views_without_id)):
                    view = all_views_without_id[all_view_id]
                    if view not in whole_state_views:
                        whole_state_views.append(view)
                        whole_state_actions.append(all_actions[all_view_id])
                
                all_views_for_mark = []
                _ = self._scroll_to_top(scroller, all_views_for_mark, top_state)
            action, candidate_actions, target_view, thought = self._get_action_from_views_actions(
                views=whole_state_views, candidate_actions=whole_state_actions, state_strs=whole_state_strs, action_history=self.__action_history, thought_history=self.__thought_history)

            if isinstance(action, list):
                last_state = None
                for eventid in range(len(action) - 1):
                    self.device.send_event(action[eventid])
                    last_state = self.device.get_current_state()
                self.__action_history.append(current_state.get_action_descv2(action[-1], target_view))
                self.__thought_history.append(thought)
                return last_state, action[-1]
            '''
            end for dealing with scrollers
            '''
        else:
            action, candidate_actions, target_view, thought = self._get_action_from_views_actions(
                current_state=current_state, action_history=self.__action_history, thought_history=self.__thought_history, state_strs=current_state.state_str)
        
        if action == FINISHED:
            return None, FINISHED
        if action is not None:
            self.__action_history.append(current_state.get_action_descv2(action, target_view))
            self.__thought_history.append(thought)
            return None, action

        if self.__random_explore:
            self.logger.info("Trying random event.")
            action = random.choice(candidate_actions)
            self.__action_history.append(current_state.get_action_descv2(action, target_view))
            self.__thought_history.append('random trying')
            return None, action

        stop_app_intent = self.app.get_stop_intent()
        self.logger.info("Cannot find an exploration target. Trying to restart app...")
        self.__action_history.append('- stop the app')
        self.__thought_history.append("couldn't find a exploration target, stop the app")
        self.__event_trace += EVENT_FLAG_STOP_APP
        return None, IntentEvent(intent=stop_app_intent)
    
    def _save2yaml(self, file_name, state_prompt, idx, state_str, inputs='null'):
        if not os.path.exists(file_name):
            tmp_data = {
            'task_name': self.task,
            'step_num': 0,
            'records': []
            }
            with open(file_name, 'w', encoding='utf-8') as f:
                yaml.dump(tmp_data, f)

        with open(file_name, 'r', encoding='utf-8') as f:
            old_yaml_data = yaml.safe_load(f)
        
        new_records = old_yaml_data['records']
        new_records.append(
                {'State': state_prompt,
                'Choice': idx,
                'Input': inputs,
                'state_str': state_str}
            )
        data = {
            'task_name': self.task,
            'step_num': len(list(old_yaml_data['records'])),
            'records': new_records
        }
        with open(file_name, 'w', encoding='utf-8') as f:
            yaml.dump(data, f)

    
    def _make_prompt(self, state_prompt, action_history, is_text, state_str, view_text=None, thought_history=None, use_thoughts=False):
        introduction = '''You are a smartphone assistant to help users complete tasks by interacting with mobile apps.Given a task, the previous UI actions, and the content of current UI state, your job is to decide whether the task is already finished by the previous actions, and if not, decide which UI element in current UI state should be interacted.'''
        task_prompt = 'Task: ' + self.task
        if use_thoughts:
            history_with_thought = []
            for idx in range(len(action_history)):
                history_with_thought.append(action_history[idx] + ' Reason: ' + thought_history[idx])
        else:
            history_with_thought = action_history

        introduction = '''You are a smartphone assistant to help users complete tasks by interacting with mobile apps.Given a task, the previous UI actions, and the content of current UI state, your job is to decide whether the task is already finished by the previous actions, and if not, decide which UI element in current UI state should be interacted.'''
        task_prompt = 'Task: ' + self.task
        history_prompt = 'Previous UI actions: \n' + '\n'.join(history_with_thought)
        full_state_prompt = 'Current UI state: \n' + state_prompt
        request_prompt = "\nYour answer should always use the following format: { \"Steps\": \"...<steps usually involved to complete the above task on a smartphone>\", \"Analyses\": \"...<Analyses of the relations between the task, and relations between the previous UI actions and current UI state>\", \"Finished\": \"Yes/No\", \"Next step\": \"None or a <high level description of the next step>\", \"id\": \"an integer or -1 (if the task has been completed by previous UI actions)\", \"action\": \"tap or input\", \"input_text\": \"N/A or ...<input text>\" } \n\n**Note that the id is the id number of the UI element to interact with. If you think the task has been completed by previous UI actions, the id should be -1. If 'Finished' is 'Yes', then the 'description' of 'Next step' is 'None', otherwise it is a high level description of the next step. If the 'action' is 'tap', the 'input_text' is N/A, otherwise it is the '<input text>'. Please do not output any content other than the JSON format. **"
        prompt = introduction + '\n' + task_prompt + '\n' + history_prompt + '\n' + full_state_prompt + '\n' + request_prompt
        return prompt
    
    def _extract_input_text(self, string, start='Text: ', end=' Thought'):
        start_index = string.find(start) + len(start)
        if start_index == -1:
            start_index = 0
        end_index = string.find(end)
        substring = string[start_index:end_index] if end_index != -1 else string[start_index:]
        return substring
    
    def _extract_input_textv2(self, string):
        if string[:11] == 'InputText: ':
            return string[11:]
        else:
            return string
    
    def _get_text_view_description(self, view):
        content_description = safe_dict_get(view, 'content_description', default='')
        view_text = safe_dict_get(view, 'text', default='')

        view_desc = f"<input class='&'>#</input>"
        if view_text:
            view_desc = view_desc.replace('#', view_text)
        else:
            view_desc = view_desc.replace('#', '')
        if content_description:
            view_desc = view_desc.replace('&', content_description)
        else:
            view_desc = view_desc.replace(" class='&'", "")
        return view_desc

    def _get_action_from_views_actions(self, action_history, thought_history, views=None, candidate_actions=None, state_strs=None, current_state=None):
        '''
        get action choice from LLM based on a list of views and corresponding actions
        '''
        if current_state:
            state_prompt, candidate_actions, _, _ = current_state.get_described_actions()
            state_str = current_state.state_str
            prompt = self._make_prompt(state_prompt, action_history, is_text=False, state_str=state_str, thought_history=thought_history)
        else:
            views_with_id = []
            for id in range(len(views)):
                views_with_id.append(tools.insert_id_into_view(views[id], id))
            state_prompt = '\n'.join(views_with_id)
            state_str = tools.hash_string(state_prompt)
            prompt = self._make_prompt(state_prompt, action_history, is_text=False, state_str=state_str, thought_history=thought_history)

        ids = str([i for i in range(len(candidate_actions))])
        
        print('********************************** prompt: **********************************')
        print(prompt)
        print('********************************** end of prompt **********************************')
        response = tools.query_gpt(prompt)
        
        print(f'response: {response}')
        idx, action_type, input_text = tools.extract_action(response)
        file_name = self.device.output_dir +'/'+ self.task.replace('"', '_').replace("'", '_') + '.yaml'
        idx = int(idx)
        if idx == -1:
            return FINISHED, None, None, None
        selected_action = candidate_actions[idx]
        
        selected_view_description = tools.get_item_properties_from_id(ui_state_desc=state_prompt, view_id=idx)
        thought = ''

        if isinstance(selected_action, SetTextEvent):
            if input_text != "N/A" and input_text != None:
                selected_action.text = input_text.replace('"', '').replace(' ', '-')
                if len(selected_action.text) > 30:
                    selected_action.text = ''
            else:
                selected_action.text = ''
            self._save2yaml(file_name, state_prompt, idx, state_strs, inputs=selected_action.text)
        else:
            self._save2yaml(file_name, state_prompt, idx, state_strs, inputs='null')
        return selected_action, candidate_actions, selected_view_description, thought

    def _insert_predictions_into_state_prompt(self, state_prompt, current_state_item_descriptions):
        state_prompt_list = state_prompt.split('>\n')
        item_list = []
        for view_desc in state_prompt_list:
            if view_desc[0] == ' ':
                view_desc = view_desc[1:]
            if view_desc[-1] != '>':
                view_desc = view_desc + '>'
            view_desc_without_id = tools.get_view_without_id(view_desc)
            if view_desc_without_id in current_state_item_descriptions.keys():
                prediction = 'title=' + current_state_item_descriptions[view_desc_without_id]
                view_desc_list = view_desc.split(' ', 2)
                if len(view_desc_list) > 2:
                    inserted_view = view_desc_list[0] + ' ' + view_desc_list[1] + ' ' + prediction + ' ' + view_desc_list[2]
                else:
                    latter_part = view_desc_list[1].split('>', 1)
                    inserted_view = view_desc_list[0] + ' ' + latter_part[0] + ' ' + prediction + '>' + latter_part[1]
                if inserted_view[-1] != '>':
                    inserted_view += '>'
                item_list.append(inserted_view)
            else:
                item_list.append(view_desc)
        return '\n'.join(item_list)

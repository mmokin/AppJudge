import copy
import math
import os
import pdb
import xml.etree.ElementTree as ET
import traceback
import tools
from .utils import md5
from .input_event import TouchEvent, LongTouchEvent, ScrollEvent, SetTextEvent, KeyEvent, UIEvent
import hashlib
from treelib import Tree
import networkx as nx
import numpy as np
import shutil
import hashlib

def build_xml_recursive(view_id_map, parent_id, child_ids_map):
    """Recursively builds an XML element and its children."""
    view_dict = view_id_map.get(parent_id)
    if not view_dict:
        return None

    class_name = view_dict.get('class', 'unknown').split('.')[-1]
    tag_name = class_name.replace('$', '_')

    attributes = {}
    attributes['index'] = str(view_dict.get('temp_id', ''))
    attributes['text'] = view_dict.get('text', '')
    attributes['resource-id'] = view_dict.get('resource_id', '')
    attributes['class'] = view_dict.get('class', '')
    attributes['package'] = view_dict.get('package', '')
    attributes['content-desc'] = view_dict.get('content_description', '')
    attributes['checkable'] = str(view_dict.get('checkable', False)).lower()
    attributes['checked'] = str(view_dict.get('checked', False)).lower()
    attributes['clickable'] = str(view_dict.get('clickable', False)).lower()
    attributes['enabled'] = str(view_dict.get('enabled', False)).lower()
    attributes['focusable'] = str(view_dict.get('focusable', False)).lower()
    attributes['focused'] = str(view_dict.get('focused', False)).lower()
    attributes['scrollable'] = str(view_dict.get('scrollable', False)).lower()
    attributes['long-clickable'] = str(view_dict.get('long_clickable', False)).lower()
    attributes['password'] = str(view_dict.get('password', False)).lower()
    attributes['selected'] = str(view_dict.get('selected', False)).lower()

    bounds = view_dict.get('bounds')
    if bounds and len(bounds) == 2:
         attributes['bounds'] = f"[{bounds[0][0]},{bounds[0][1]}][{bounds[1][0]},{bounds[1][1]}]"
    else:
         attributes['bounds'] = "[0,0][0,0]"

    sanitized_attrs = {}
    for k, v in attributes.items():
        if v is None:
            sanitized_attrs[k] = ""
        elif not isinstance(v, str):
            sanitized_attrs[k] = str(v)
        else:
            sanitized_attrs[k] = v

    element = ET.Element('node', attrib=sanitized_attrs)

    if parent_id in child_ids_map:
        child_ids = sorted(child_ids_map[parent_id], key=lambda cid: view_id_map.get(cid, {}).get('temp_id', 0))
        for child_id in child_ids:
            child_element = build_xml_recursive(view_id_map, child_id, child_ids_map)
            if child_element is not None:
                element.append(child_element)

    return element


class DeviceState(object):
    """
    the state of the current device
    """

    def __init__(self, device, views, foreground_activity, activity_stack, background_services,
                 tag=None, screenshot_path=None, display_info=None):
        self.device = device
        self.foreground_activity = foreground_activity
        self.activity_stack = activity_stack if isinstance(activity_stack, list) else []
        self.background_services = background_services
        if tag is None:
            from datetime import datetime
            tag = datetime.now().strftime("%Y-%m-%d_%H%M%S")
        self.tag = tag
        self.screenshot_path = screenshot_path
        self.display_info = display_info

        self.width = 0
        self.height = 0
        if self.display_info:
            self.width = self.display_info.get('width', 0)
            self.height = self.display_info.get('height', 0)
            if not self.width or not self.height:
                device.logger.warning(f"DeviceState {self.tag}: Display info missing width/height: {self.display_info}")
        else:
            device.logger.warning(f"DeviceState {self.tag}: Missing display_info.")
        self.views = self.__parse_views(views)
        self.view_tree = {} 
        self.search_content = ""
        self.possible_events = None
        if views and len(views) > 0:
            try:
                self.view_tree = {}
                self.__assemble_view_tree(self.view_tree, self.views)
            except IndexError:
                device.logger.warning(f"Could not assemble view tree for state {self.tag}. Views list might be unexpectedly empty or malformed after parsing.")
                self.view_tree = {}
            except Exception as e:
                device.logger.error(f"Unexpected error assembling view tree for state {self.tag}: {e}")
                device.logger.error(traceback.format_exc())
                self.view_tree = {}
        else:
            device.logger.warning(f"Received empty views list for state {self.tag}. Initializing empty view tree.")
            self.view_tree = {}
            
        self.state_str = self.__get_state_str()
        self.structure_str = self.__get_content_free_state_str()
        self.tag = tag if tag is not None else self.state_str
        self._save_important_view_ids()

    @property
    def activity_short_name(self):
        return self.foreground_activity.split('.')[-1]
    
        
    def _save_important_view_ids(self):
        if self.device.output_dir is None:
             return
        view_ids_dir = os.path.join(self.device.output_dir, "states_view_ids")
        os.makedirs(view_ids_dir, exist_ok=True)
        view_ids_path = os.path.join(view_ids_dir, f"state_{self.tag}_views.txt")
        
        important_view_ids = getattr(self, 'important_view_ids', [])
        if not important_view_ids:
             pass

        try:
            with open(view_ids_path, 'w', encoding='utf-8') as f:
                f.write(str(important_view_ids))
        except Exception as e:
            self.device.logger.error(f"Failed to save important view IDs to {view_ids_path}: {e}")
            self.device.logger.error(traceback.format_exc())

    def to_dict(self):
        state = {'tag': self.tag,
                 'state_str': self.state_str,
                 'state_str_content_free': self.structure_str,
                 'foreground_activity': self.foreground_activity,
                 'activity_stack': self.activity_stack,
                 'background_services': self.background_services,
                 'width': self.device.get_width(refresh=True),
                 'height': self.device.get_height(refresh=False),
                 'views': self.views}
        return state

    def to_json(self):
        import json
        return json.dumps(self.to_dict(), indent=2)

    def __parse_views(self, raw_views):
        views = []
        if not raw_views or len(raw_views) == 0:
            return views

        for view_dict in raw_views:
            processed_view = copy.deepcopy(view_dict)

            cls = processed_view.get('class', '')
            res_id = processed_view.get('resource_id', '')
            text = processed_view.get('text', '')
            cont_desc = processed_view.get('content_description', '')
            
            text = text if text is not None else ""
            cont_desc = cont_desc if cont_desc is not None else ""
            
            processed_view['view_str'] = f"class={cls};res={res_id};text={text[:20]};desc={cont_desc[:20]};bounds={processed_view.get('bounds', '[0,0][0,0]')}"

            views.append(processed_view)
        return views

    def __assemble_view_tree(self, root_view, views):
        if not len(self.view_tree):
            self.view_tree = copy.deepcopy(views[0])
            self.__assemble_view_tree(self.view_tree, views)
        else:
            children = list(enumerate(root_view["children"]))
            if not len(children):
                return
            for i, j in children:
                root_view["children"][i] = copy.deepcopy(self.views[j])
                self.__assemble_view_tree(root_view["children"][i], views)

    def __generate_view_strs(self):
        for view_dict in self.views:
            self.__get_view_str(view_dict)

    @staticmethod
    def __calculate_depth(views):
        root_view = None
        for view in views:
            if DeviceState.__safe_dict_get(view, 'parent') == -1:
                root_view = view
                break
        DeviceState.__assign_depth(views, root_view, 0)

    @staticmethod
    def __assign_depth(views, view_dict, depth):
        view_dict['depth'] = depth
        for view_id in DeviceState.__safe_dict_get(view_dict, 'children', []):
            DeviceState.__assign_depth(views, views[view_id], depth + 1)

    def __get_state_str(self):
        state_str_raw = self.__get_state_str_raw()
        return md5(state_str_raw)

    def __get_state_str_raw(self):
        if self.device.humanoid is not None:
            import json
            from xmlrpc.client import ServerProxy
            proxy = ServerProxy("http://%s/" % self.device.humanoid)
            return proxy.render_view_tree(json.dumps({
                "view_tree": self.view_tree,
                "screen_res": [self.device.display_info["width"],
                               self.device.display_info["height"]]
            }))
        else:
            view_signatures = set()
            for view in self.views:
                view_signature = DeviceState.__get_view_signature(view)
                if view_signature:
                    view_signatures.add(view_signature)
            return "%s{%s}" % (self.foreground_activity, ",".join(sorted(view_signatures)))

    def __get_content_free_state_str(self):
        if self.device.humanoid is not None:
            import json
            from xmlrpc.client import ServerProxy
            proxy = ServerProxy("http://%s/" % self.device.humanoid)
            state_str = proxy.render_content_free_view_tree(json.dumps({
                "view_tree": self.view_tree,
                "screen_res": [self.device.display_info["width"],
                               self.device.display_info["height"]]
            }))
        else:
            view_signatures = set()
            for view in self.views:
                view_signature = DeviceState.__get_content_free_view_signature(view)
                if view_signature:
                    view_signatures.add(view_signature)
            state_str = "%s{%s}" % (self.foreground_activity, ",".join(sorted(view_signatures)))
        import hashlib
        return hashlib.md5(state_str.encode('utf-8')).hexdigest()

    def __get_search_content(self):
        """
        get a text for searching the state
        :return: str
        """
        words = [",".join(self.__get_property_from_all_views("resource_id")),
                 ",".join(self.__get_property_from_all_views("text"))]
        return "\n".join(words)

    def __get_property_from_all_views(self, property_name):
        """
        get the values of a property from all views
        :return: a list of property values
        """
        property_values = set()
        for view in self.views:
            property_value = DeviceState.__safe_dict_get(view, property_name)
            if property_value:
                property_values.add(property_value)
        return property_values

    def save2dir(self, output_dir=None):
        try:
            if output_dir is None:
                if self.device.output_dir is None:
                    return
                else:
                    output_dir = os.path.join(self.device.output_dir, "states")
            if not os.path.exists(output_dir):
                os.makedirs(output_dir)
            dest_state_json_path = "%s/state_%s.json" % (output_dir, self.tag)
            if self.device.adapters[self.device.minicap]:
                dest_screenshot_path = "%s/screen_%s.jpg" % (output_dir, self.tag)
            else:
                dest_screenshot_path = "%s/screen_%s.png" % (output_dir, self.tag)
            state_json_file = open(dest_state_json_path, "w")
            state_json_file.write(self.to_json())
            state_json_file.close()
            import shutil
            shutil.copyfile(self.screenshot_path, dest_screenshot_path)
            self.screenshot_path = dest_screenshot_path
            
            elements_dir = os.path.join(os.path.dirname(output_dir), "elements")
            os.makedirs(elements_dir, exist_ok=True)
            xml_file_path = os.path.join(elements_dir, f"{self.state_str}.xml")

            if self.views:
                view_id_map = {v['temp_id']: v for v in self.views}
                child_ids_map = {}
                root_ids = []
                for view_dict in self.views:
                    parent_id = view_dict.get('parent', -1)
                    view_id = view_dict.get('temp_id')
                    if parent_id == -1:
                        root_ids.append(view_id)
                    else:
                        if parent_id not in child_ids_map:
                            child_ids_map[parent_id] = []
                        child_ids_map[parent_id].append(view_id)

                root_id_to_build = 0 if 0 in view_id_map else (root_ids[0] if root_ids else None)

                if root_id_to_build is not None:
                    root_element = build_xml_recursive(view_id_map, root_id_to_build, child_ids_map)
                    if root_element is not None:
                         rotation = '0'
                         if hasattr(self, 'display_info') and self.display_info:
                             rotation = str(self.display_info.get('rotation', 0))
                             
                         hierarchy_root = ET.Element('hierarchy', attrib={'rotation': rotation})
                         hierarchy_root.append(root_element)
                         tree = ET.ElementTree(hierarchy_root)
                         self.device.logger.info(f"Attempting to write XML for state {self.state_str} to {xml_file_path}")
                         try:
                             tree.write(xml_file_path, encoding='utf-8', xml_declaration=True)
                             self.device.logger.info(f"Successfully wrote XML for state {self.state_str}")
                         except Exception as xml_write_e:
                             self.device.logger.error(f"Failed to write XML state to {xml_file_path}: {xml_write_e}")
                             self.device.logger.error(traceback.format_exc())
                    else:
                         self.device.logger.warning(f"Could not build XML root for state {self.state_str}")
                else:
                     self.device.logger.warning(f"Could not find root view for state {self.state_str} (Root IDs: {root_ids})")
            else:
                self.device.logger.warning(f"No views found for state {self.state_str}, cannot save XML.")
        except Exception as e:
            self.device.logger.warning(e)

    def save_view_img(self, view_dict, output_dir=None):
        try:
            if output_dir is None:
                if self.device.output_dir is None:
                    return
                else:
                    output_dir = os.path.join(self.device.output_dir, "views")
            if not os.path.exists(output_dir):
                os.makedirs(output_dir)
            view_str = view_dict['view_str']
            view_hash = hashlib.md5(view_str.encode('utf-8')).hexdigest()
            if self.device.adapters[self.device.minicap]:
                view_file_path = "%s/view_%s.jpg" % (output_dir, view_hash)
            else:
                view_file_path = "%s/view_%s.png" % (output_dir, view_hash)
            if os.path.exists(view_file_path):
                return
            from PIL import Image
            view_bound = view_dict['bounds']
            original_img = Image.open(self.screenshot_path)
            view_img = original_img.crop((min(original_img.width - 1, max(0, view_bound[0][0])),
                                          min(original_img.height - 1, max(0, view_bound[0][1])),
                                          min(original_img.width, max(0, view_bound[1][0])),
                                          min(original_img.height, max(0, view_bound[1][1]))))
            view_img.convert("RGB").save(view_file_path)
        except Exception as e:
            self.device.logger.warning(e)

    def is_different_from(self, another_state):
        """
        compare this state with another
        @param another_state: DeviceState
        @return: boolean, true if this state is different from other_state
        """
        return self.state_str != another_state.state_str

    @staticmethod
    def __get_view_signature(view_dict):
        """
        get the signature of the given view
        @param view_dict: dict, an element of list DeviceState.views
        @return:
        """
        if 'signature' in view_dict:
            return view_dict['signature']

        view_text = DeviceState.__safe_dict_get(view_dict, 'text', "None")
        if view_text is None or len(view_text) > 50:
            view_text = "None"

        resource_id = DeviceState.__safe_dict_get(view_dict, 'resource_id', "None")
        content_desc = DeviceState.__safe_dict_get(view_dict, 'content_description', "None")
        
        position_suffix = ""
        
        needs_position = False
        
        if (view_text == "None" and resource_id == "None" and content_desc == "None"):
            needs_position = True
        
        generic_ids = ['title_group', 'list', 'container', 'wrapper', 'item', 'button', 'view']
        if resource_id != "None" and any(generic in resource_id.lower() for generic in generic_ids):
            if view_text == "None" and content_desc == "None":
                needs_position = True
        
        if needs_position:
            bounds = view_dict.get('bounds')
            if bounds and len(bounds) == 2:
                center_x = (bounds[0][0] + bounds[1][0]) // 2
                center_y = (bounds[0][1] + bounds[1][1]) // 2
                grid_x = center_x // 108
                grid_y = center_y // 120
                position_suffix = "[grid:%d,%d]" % (grid_x, grid_y)

        signature = "[class]%s[resource_id]%s[text]%s[%s,%s,%s]%s" % \
                    (DeviceState.__safe_dict_get(view_dict, 'class', "None"),
                     resource_id,
                     view_text,
                     DeviceState.__key_if_true(view_dict, 'enabled'),
                     DeviceState.__key_if_true(view_dict, 'checked'),
                     DeviceState.__key_if_true(view_dict, 'selected'),
                     position_suffix)
        view_dict['signature'] = signature
        return signature

    @staticmethod
    def __get_content_free_view_signature(view_dict):
        """
        get the content-free signature of the given view
        @param view_dict: dict, an element of list DeviceState.views
        @return:
        """
        if 'content_free_signature' in view_dict:
            return view_dict['content_free_signature']
        content_free_signature = "[class]%s[resource_id]%s" % \
                                 (DeviceState.__safe_dict_get(view_dict, 'class', "None"),
                                  DeviceState.__safe_dict_get(view_dict, 'resource_id', "None"))
        view_dict['content_free_signature'] = content_free_signature
        return content_free_signature

    def __get_view_str(self, view_dict):
        """
        get a string which can represent the given view
        @param view_dict: dict, an element of list DeviceState.views
        @return:
        """
        if 'view_str' in view_dict:
            return view_dict['view_str']
        view_signature = DeviceState.__get_view_signature(view_dict)
        parent_strs = []
        for parent_id in self.get_all_ancestors(view_dict):
            parent_strs.append(DeviceState.__get_view_signature(self.views[parent_id]))
        parent_strs.reverse()
        child_strs = []
        for child_id in self.get_all_children(view_dict):
            child_strs.append(DeviceState.__get_view_signature(self.views[child_id]))
        child_strs.sort()
        view_str = "Activity:%s\nSelf:%s\nParents:%s\nChildren:%s" % \
                   (self.foreground_activity, view_signature, "//".join(parent_strs), "||".join(child_strs))
        import hashlib
        view_str = hashlib.md5(view_str.encode('utf-8')).hexdigest()
        view_dict['view_str'] = view_str
        return view_str

    def __get_view_structure(self, view_dict):
        """
        get the structure of the given view
        :param view_dict: dict, an element of list DeviceState.views
        :return: dict, representing the view structure
        """
        if 'view_structure' in view_dict:
            return view_dict['view_structure']
        width = DeviceState.get_view_width(view_dict)
        height = DeviceState.get_view_height(view_dict)
        class_name = DeviceState.__safe_dict_get(view_dict, 'class', "None")
        children = {}

        root_x = view_dict['bounds'][0][0]
        root_y = view_dict['bounds'][0][1]

        child_view_ids = self.__safe_dict_get(view_dict, 'children')
        if child_view_ids:
            for child_view_id in child_view_ids:
                child_view = self.views[child_view_id]
                child_x = child_view['bounds'][0][0]
                child_y = child_view['bounds'][0][1]
                relative_x, relative_y = child_x - root_x, child_y - root_y
                children["(%d,%d)" % (relative_x, relative_y)] = self.__get_view_structure(child_view)

        view_structure = {
            "%s(%d*%d)" % (class_name, width, height): children
        }
        view_dict['view_structure'] = view_structure
        return view_structure

    @staticmethod
    def __key_if_true(view_dict, key):
        return key if (key in view_dict and view_dict[key]) else ""

    @staticmethod
    def __safe_dict_get(view_dict, key, default=None):
        return_itm = view_dict[key] if (key in view_dict) else default
        if return_itm == None:
            return_itm = ''
        return return_itm
    
    @staticmethod
    def get_view_center(view_dict):
        """
        return the center point in a view
        @param view_dict: dict, an element of DeviceState.views
        @return: a pair of int
        """
        bounds = view_dict['bounds']
        return (bounds[0][0] + bounds[1][0]) / 2, (bounds[0][1] + bounds[1][1]) / 2

    @staticmethod
    def get_view_width(view_dict):
        """
        return the width of a view
        @param view_dict: dict, an element of DeviceState.views
        @return: int
        """
        bounds = view_dict['bounds']
        return int(math.fabs(bounds[0][0] - bounds[1][0]))

    @staticmethod
    def get_view_height(view_dict):
        """
        return the height of a view
        @param view_dict: dict, an element of DeviceState.views
        @return: int
        """
        bounds = view_dict['bounds']
        return int(math.fabs(bounds[0][1] - bounds[1][1]))

    def get_all_ancestors(self, view_dict):
        """
        Get temp view ids of the given view's ancestors
        :param view_dict: dict, an element of DeviceState.views
        :return: list of int, each int is an ancestor node id
        """
        result = []
        parent_id = self.__safe_dict_get(view_dict, 'parent', -1)
        if 0 <= parent_id < len(self.views):
            result.append(parent_id)
            result += self.get_all_ancestors(self.views[parent_id])
        return result

    def get_all_children(self, view_dict):
        """
        Get temp view ids of the given view's children
        :param view_dict: dict, an element of DeviceState.views
        :return: set of int, each int is a child node id
        """
        children = self.__safe_dict_get(view_dict, 'children')
        if not children:
            return set()
        children = set(children)
        for child in children:
            children_of_child = self.get_all_children(self.views[child])
            children.union(children_of_child)
        return children

    def get_app_activity_depth(self, app):
        """
        Get the depth of the app's activity in the activity stack
        :param app: App
        :return: the depth of app's activity, -1 for not found
        """
        depth = 0
        for activity_str in self.activity_stack:
            if app.package_name in activity_str:
                return depth
            depth += 1
        return -1

    def get_possible_input(self):
        """
        Get a list of possible input events for this state
        :return: list of InputEvent
        """
        if self.possible_events:
            return [] + self.possible_events
        possible_events = []
        enabled_view_ids = []
        touch_exclude_view_ids = set()
        for view_dict in self.views:
            if self.__safe_dict_get(view_dict, 'enabled') and \
                    self.__safe_dict_get(view_dict, 'visible') and \
                    self.__safe_dict_get(view_dict, 'resource_id') not in \
               ['android:id/navigationBarBackground',
                'android:id/statusBarBackground']:
                enabled_view_ids.append(view_dict['temp_id'])

        for view_id in enabled_view_ids:
            if self.__safe_dict_get(self.views[view_id], 'clickable'):
                possible_events.append(TouchEvent(view=self.views[view_id]))
                touch_exclude_view_ids.add(view_id)
                touch_exclude_view_ids.union(self.get_all_children(self.views[view_id]))

        for view_id in enabled_view_ids:
            if self.__safe_dict_get(self.views[view_id], 'scrollable'):
                possible_events.append(ScrollEvent(view=self.views[view_id], direction="UP"))
                possible_events.append(ScrollEvent(view=self.views[view_id], direction="DOWN"))
                possible_events.append(ScrollEvent(view=self.views[view_id], direction="LEFT"))
                possible_events.append(ScrollEvent(view=self.views[view_id], direction="RIGHT"))

        for view_id in enabled_view_ids:
            if self.__safe_dict_get(self.views[view_id], 'checkable'):
                possible_events.append(TouchEvent(view=self.views[view_id]))
                touch_exclude_view_ids.add(view_id)
                touch_exclude_view_ids.union(self.get_all_children(self.views[view_id]))

        for view_id in enabled_view_ids:
            if self.__safe_dict_get(self.views[view_id], 'long_clickable'):
                possible_events.append(LongTouchEvent(view=self.views[view_id]))

        for view_id in enabled_view_ids:
            if self.__safe_dict_get(self.views[view_id], 'editable'):
                possible_events.append(SetTextEvent(view=self.views[view_id], text="HelloWorld"))
                touch_exclude_view_ids.add(view_id)
                pass



        self.possible_events = possible_events
        return [] + possible_events
    
    def _get_self_ancestors_property(self, view, key, default=None):
        all_views = [view] + [self.views[i] for i in self.get_all_ancestors(view)]
        for v in all_views:
            value = self.__safe_dict_get(v, key)
            if value:
                return value
        return default
    

    def _merge_text(self, view_text, content_description):
        text = ''
        if view_text:
            view_text = view_text.replace('\n', '  ')
            view_text = f'{view_text[:20]}...' if len(view_text) > 20 else view_text
            text += view_text
            text += ' '
        if content_description:
            content_description = content_description.replace('\n', '  ')
            content_description = f'{content_description[:20]}...' if len(content_description) > 20 else content_description
            text += content_description
        return text
        
    def _remove_view_ids(self, views):
        import re
        removed_views = []
        for view_desc in views:
            view_desc_without_id = tools.get_view_without_id(view_desc)
            removed_views.append(view_desc_without_id)
        return removed_views

    def get_described_actions_bk(self, prefix=''):
        """
        Get a text description of current state
        """
        enabled_view_ids = []
        for view_dict in self.views:
            if self.__safe_dict_get(view_dict, 'visible') and \
                self.__safe_dict_get(view_dict, 'resource_id') not in \
               ['android:id/navigationBarBackground',
                'android:id/statusBarBackground']:
                enabled_view_ids.append(view_dict['temp_id'])
        
        text_frame = "<p id=@ class='&'>#</p>"
        btn_frame = "<button id=@ class='&' checked=$>#</button>"
        input_frame = "<input id=@ class='&' >#</input>"
        scroll_down_frame = "<div id=@ class='scroller'>scroll down</div>"
        scroll_up_frame = "<div id=@ class='scroller'>scroll up</div>"

        view_descs = []
        available_actions = []
        views_without_id = self._remove_view_ids(view_descs)

        for view_id in enabled_view_ids:
            view = self.views[view_id]
            clickable = self._get_self_ancestors_property(view, 'clickable')
            scrollable = self.__safe_dict_get(view, 'scrollable')
            checkable = self._get_self_ancestors_property(view, 'checkable')
            long_clickable = self._get_self_ancestors_property(view, 'long_clickable')
            editable = self.__safe_dict_get(view, 'editable')
            actionable = clickable or scrollable or checkable or long_clickable or editable
            checked = self.__safe_dict_get(view, 'checked', default=False)
            selected = self.__safe_dict_get(view, 'selected', default=False)
            content_description = self.__safe_dict_get(view, 'content_description', default='')
            view_text = self.__safe_dict_get(view, 'text', default='')
            view_class = self.__safe_dict_get(view, 'class').split('.')[-1]
            if not content_description and not view_text and not scrollable:
                continue
            
            if editable:
                view_desc = input_frame.replace('@', str(len(view_descs))).replace('#', view_text)
                if content_description:
                    view_desc = view_desc.replace('&', content_description)
                else:
                    view_desc = view_desc.replace(" class='&'", "")
                view_descs.append(view_desc)
                available_actions.append(SetTextEvent(view=view, text='HelloWorld'))
            elif (clickable or checkable or long_clickable):
                
                view_desc = btn_frame.replace('@', str(len(view_descs))).replace('#', view_text).replace('$', str(checked or selected))

                if content_description:
                    view_desc = view_desc.replace('&', content_description)
                else:
                    view_desc = view_desc.replace(" class='&'", "")

                view_descs.append(view_desc)

                available_actions.append(TouchEvent(view=view))
            elif scrollable:
                view_descs.append(scroll_up_frame.replace('@', str(len(view_descs))))
                available_actions.append(ScrollEvent(view=view, direction='UP'))
                view_descs.append(scroll_down_frame.replace('@', str(len(view_descs))))
                available_actions.append(ScrollEvent(view=view, direction='DOWN'))
            else:
                view_desc = text_frame.replace('@', str(len(view_descs))).replace('#', view_text)

                if content_description:
                    view_desc = view_desc.replace('&', content_description)
                else:
                    view_desc = view_desc.replace(" class='&'", "")
                view_descs.append(view_desc)

                available_actions.append(TouchEvent(view=view))
        view_descs.append(f"<button id={len(view_descs)} class='ImageButton'>go back</button>")
        available_actions.append(KeyEvent(name='BACK'))
        state_desc = prefix
        state_desc += '\n '.join(view_descs)
        
        return state_desc, available_actions, views_without_id

        
    def _build_view_graph(self):        
        view_graph = nx.DiGraph()
        for view_id in range(1, len(self.views)):
            view = self.views[view_id]
            parentid = view['parent']
            view_graph.add_edge(parentid, view_id)
        return view_graph

    def visualize_graph(self, graph):
        import matplotlib.pyplot as plt
        nx.draw(graph, with_labels=True, font_weight='bold')
        plt.show()
    
    def _adjust_view_clickability(self):
        '''make the view unclickable if it has clickable successors'''
        for view_id in range(1, len(self.views)):
            if self.__safe_dict_get(self.views[view_id], 'clickable'):
                successors = self._extract_all_children(view_id)
                for successor in successors:
                    if successor != view_id and self.__safe_dict_get(self.views[successor], 'clickable', False):
                        self.views[view_id]['clickable'] = False
                        break
            if self.__safe_dict_get(self.views[view_id], 'checkable'):
                successors = self._extract_all_children(view_id)
                for successor in successors:
                    if successor != view_id and self.__safe_dict_get(self.views[successor], 'checkable', False):
                        self.views[view_id]['checkable'] = False
                        break
    
    def _get_ancestor_id(self, view, key, default=None):
        if self.__safe_dict_get(view, key=key, default=False):
            return view['temp_id']
        all_views = [view] + [self.views[i] for i in self.get_all_ancestors(view)]
        for v in all_views:
            value = self.__safe_dict_get(v, key)
            if value:
                return v['temp_id']
        return default
    
    def _extract_all_children(self, id):
        successors = []
        successors_of_view = nx.dfs_successors(self.view_graph, source=id, depth_limit=100)
        for k, v in successors_of_view.items():
            for successor_id in v:
                if successor_id not in successors and successor_id != id:
                    successors.append(successor_id)
        return successors
    def _merge_textv2(self, children_ids, remove_time_and_ip=False, important_view_ids=[]):
        texts, content_descriptions = [], []
        for childid in children_ids:

            if not self.__safe_dict_get(self.views[childid], 'visible') or \
                self.__safe_dict_get(self.views[childid], 'resource_id') in \
               ['android:id/navigationBarBackground',
                'android:id/statusBarBackground']:
                continue          

            text = self.__safe_dict_get(self.views[childid], 'text', default='')
            if len(text) > 50:
                text = text[:50]

            if remove_time_and_ip:
                text = self._remove_ip_and_date(text)

            if text != '':
                texts.append(text)
                important_view_ids.append([text, childid])

            content_description = self.__safe_dict_get(self.views[childid], 'content_description', default='')
            if len(content_description) > 50:
                content_description = content_description[:50]

            if remove_time_and_ip:
                content_description = self._remove_ip_and_date(content_description)

            if content_description != '':
                important_view_ids.append([content_description, childid])
                content_descriptions.append(content_description)

        merged_text = '<br>'.join(texts) if len(texts) > 0 else ''
        merged_desc = '<br>'.join(content_descriptions) if len(content_descriptions) > 0 else ''
        return merged_text, merged_desc, important_view_ids
    
    def _get_children_checked(self, children_ids):
        for childid in children_ids:
            if self.__safe_dict_get(self.views[childid], 'checked', default=False):
                return True
        return False
    
    def _get_children_checkable(self, children_ids):
        for childid in children_ids:
            if self.__safe_dict_get(self.views[childid], 'checkable', default=False):
                return True
        return False
    
    def _has_clickable_children(self, id):
        children = self._extract_all_children(id)
        for child_view_id in children:
            clickable = self.__safe_dict_get(self.views[child_view_id], 'clickable', default=False)
            checkable = self.__safe_dict_get(self.views[child_view_id], 'checkable', default=False) 
            if clickable or checkable:
                return True
        return False
    


    
    def get_described_actions(self, prefix='', remove_time_and_ip=False,
                                merge_buttons =True, add_edit_box = True, add_check_box = True, add_pure_text = True):
        """
        Get a text description of current state
        """
        enabled_view_ids = []
        for view_dict in self.views:
            if self.__safe_dict_get(view_dict, 'visible') and \
                self.__safe_dict_get(view_dict, 'resource_id') not in \
               ['android:id/navigationBarBackground',
                'android:id/statusBarBackground']:
                enabled_view_ids.append(view_dict['temp_id'])
        
        text_frame = "<p id=@ text='&'>#</p>"
        btn_frame = "<button id=@ text='&' checked=$>#</button>"
        checkbox_frame = "<checkbox id=@ checked=$ text='&'>#</checkbox>"
        input_frame = "<input id=@ text='&' >#</input>"
        scroll_down_frame = "<div id=@ class='scroller'>scroll down</div>"
        scroll_up_frame = "<div id=@ class='scroller'>scroll up</div>"

        view_descs = []
        available_actions = []
        removed_view_ids = []

        important_view_ids = []

        for view_id in enabled_view_ids:
            if view_id in removed_view_ids:
                continue
            view = self.views[view_id]
            clickable = self._get_self_ancestors_property(view, 'clickable')
            scrollable = self.__safe_dict_get(view, 'scrollable')
            checkable = self._get_self_ancestors_property(view, 'checkable')
            long_clickable = self._get_self_ancestors_property(view, 'long_clickable')
            editable = self.__safe_dict_get(view, 'editable')
            actionable = clickable or scrollable or checkable or long_clickable or editable
            checked = self.__safe_dict_get(view, 'checked', default=False)
            selected = self.__safe_dict_get(view, 'selected', default=False)
            content_description = self.__safe_dict_get(view, 'content_description', default='')
            view_text = self.__safe_dict_get(view, 'text', default='')
            view_class = self.__safe_dict_get(view, 'class').split('.')[-1]
            if not content_description and not view_text and not scrollable:
                continue

            if editable:
                view_desc = input_frame.replace('@', str(len(view_descs))).replace('#', view_text)
                if content_description:
                    view_desc = view_desc.replace('&', content_description)
                else:
                    view_desc = view_desc.replace(" text='&'", "")
                view_descs.append(view_desc)
                available_actions.append(SetTextEvent(view=view, text='HelloWorld'))
                important_view_ids.append([content_description + view_text,view_id])

            elif checkable:
                view_desc = checkbox_frame.replace('@', str(len(view_descs))).replace('#', view_text).replace('$', str(checked or selected))
                if content_description:
                    view_desc = view_desc.replace('&', content_description)
                else:
                    view_desc = view_desc.replace(" text='&'", "")
                view_descs.append(view_desc)
                if add_check_box:
                    available_actions.append(TouchEvent(view=view))
                else:
                    available_actions.append(None)
            elif clickable:
                if merge_buttons:
                    clickable_ancestor_id = self._get_ancestor_id(view=view, key='clickable')
                    if not clickable_ancestor_id:
                        clickable_ancestor_id = self._get_ancestor_id(view=view, key='checkable')
                    clickable_children_ids = self._extract_all_children(id=clickable_ancestor_id)

                    if view_id not in clickable_children_ids:
                        clickable_children_ids.append(view_id)

                    view_text, content_description, important_view_ids = self._merge_textv2(clickable_children_ids,
                                                                                            remove_time_and_ip,
                                                                                            important_view_ids)
                    checked = self._get_children_checked(clickable_children_ids)
                if not view_text and not content_description:
                    continue
                view_desc = btn_frame.replace('@', str(len(view_descs))).replace('#', view_text)
                if content_description:
                    view_desc = view_desc.replace('&', content_description)
                else:
                    view_desc = view_desc.replace(" text='&'", "")
                view_descs.append(view_desc)

                available_actions.append(TouchEvent(view=view))
                if merge_buttons:
                    for clickable_child in clickable_children_ids:
                        if clickable_child in enabled_view_ids and clickable_child != view_id:
                            removed_view_ids.append(clickable_child)



            elif scrollable:
                continue
            else:
                
                if remove_time_and_ip:
                    view_text = self._remove_ip_and_date(view_text)
                    content_description = self._remove_ip_and_date(content_description)

                view_desc = text_frame.replace('@', str(len(view_descs))).replace('#', view_text)

                if content_description:
                    view_desc = view_desc.replace('&', content_description)
                else:
                    view_desc = view_desc.replace(" text='&'", "")
                view_descs.append(view_desc)

                important_view_ids.append([content_description + view_text,view_id])

                available_actions.append(TouchEvent(view=view))
        view_descs.append(f"<button id={len(view_descs)}>go back</button>")
        available_actions.append(KeyEvent(name='BACK'))
        state_desc = prefix
        state_desc += '\n'.join(view_descs)
        
        views_without_id = self._remove_view_ids(view_descs)

        return state_desc, available_actions, views_without_id, important_view_ids
    
    def get_view_desc(self, view):
        content_description = self.__safe_dict_get(view, 'content_description', default='')
        view_text = self.__safe_dict_get(view, 'text', default='')
        scrollable = self.__safe_dict_get(view, 'scrollable')
        clickable = self._get_self_ancestors_property(view, 'clickable')
        checkable = self._get_self_ancestors_property(view, 'checkable')
        long_clickable = self._get_self_ancestors_property(view, 'long_clickable')
        editable = self.__safe_dict_get(view, 'editable')
        view_class = self.__safe_dict_get(view, 'class').split('.')[-1]
        text = self._merge_text(view_text, content_description)
        checked = self.__safe_dict_get(view, 'checked', default=False)
        selected = self.__safe_dict_get(view, 'selected', default=False)

        if editable:
            view_desc = f"<input class='&'>#</input>"
            if view_text:
                view_desc = view_desc.replace('#', view_text)
            else:
                view_desc = view_desc.replace('#', '')
            if content_description:
                view_desc = view_desc.replace('&', content_description)
            else:
                view_desc = view_desc.replace(" class='&'", "")
        elif (clickable or checkable or long_clickable):

            view_id = view['temp_id']

            clickable_ancestor_id = self._get_ancestor_id(view=view, key='clickable')
            if not clickable_ancestor_id:
                clickable_ancestor_id = self._get_ancestor_id(view=view, key='checkable')
            if not clickable_ancestor_id:
                clickable_ancestor_id = self._get_ancestor_id(view=view, key='long_clickable')
            clickable_children_ids = self._extract_all_children(id=clickable_ancestor_id)

            if view_id not in clickable_children_ids:
                clickable_children_ids.append(view_id)
                
            view_text, content_description, important_view_ids = self._merge_textv2(clickable_children_ids, False, [])
            checked = self._get_children_checked(clickable_children_ids)


            view_desc = f"<button checked=$ class='&'>#</button>".replace('$', str(checked or selected))
            if view_text:
                view_desc = view_desc.replace('#', view_text)
            else:
                view_desc = view_desc.replace('#', '')
            if content_description:
                view_desc = view_desc.replace('&', content_description)
            else:
                view_desc = view_desc.replace(" class='&'", "")

        elif scrollable:
            view_desc = f"<div class='scroller'>scroll the screen</div>"
        else:
            view_desc = f"<p class='&'>#</p>"
            if view_text:
                view_desc = view_desc.replace('#', view_text)
            else:
                view_desc = view_desc.replace('#', '')
            if content_description:
                view_desc = view_desc.replace('&', content_description)
            else:
                view_desc = view_desc.replace(" class='&'", "")
        return view_desc
    
    def get_action_desc(self, action):
        desc = action.event_type
        if isinstance(action, KeyEvent):
            view_desc = "<button class='ImageButton'>go back</button>"
            desc = '- TapOn: ' + view_desc
        if isinstance(action, UIEvent):
            view_desc = self.get_view_desc(action.view)
            if isinstance(action, LongTouchEvent):
                desc = '- LongTapOn: ' + view_desc
            elif isinstance(action, SetTextEvent):
                desc = '- TapOn: ' + view_desc  + ' InputText: ' + action.text
            elif isinstance(action, ScrollEvent):
                desc = f'- Scroll{action.direction.lower()}: ' + view_desc
            else:
                desc = '- TapOn: ' + view_desc
        return desc
    
    def get_action_descv2(self, action, view_desc):
        desc = action.event_type
        if isinstance(action, KeyEvent):
            desc = '- TapOn: ' + view_desc
        if isinstance(action, UIEvent):
            if isinstance(action, LongTouchEvent):
                desc = '- LongTapOn: ' + view_desc
            elif isinstance(action, SetTextEvent):
                desc = '- TapOn: ' + view_desc  + ' InputText: ' + action.text
            elif isinstance(action, ScrollEvent):
                desc = f'- Scroll{action.direction.lower()}: ' + view_desc
            else:
                desc = '- TapOn: ' + view_desc
        return desc
    
    def view_scrollable(self, view_dict):
        visible = False
        if self.__safe_dict_get(view_dict, 'visible') and \
            self.__safe_dict_get(view_dict, 'resource_id') not in \
            ['android:id/navigationBarBackground',
            'android:id/statusBarBackground']:
            visible = True
        if not visible:
            return False

        clickable = self._get_self_ancestors_property(view_dict, 'clickable')
        scrollable = self.__safe_dict_get(view_dict, 'scrollable')
        checkable = self._get_self_ancestors_property(view_dict, 'checkable')
        long_clickable = self._get_self_ancestors_property(view_dict, 'long_clickable')
        editable = self.__safe_dict_get(view_dict, 'editable')

        if editable or clickable or checkable or long_clickable:
            return False
        elif scrollable:
            return True
        else:
            return False
    
    def _remove_ip_and_date(self, string, remove_candidates=None):
        if not string:
            return string
        import re
        if not remove_candidates:
            remove_candidates = ['hr', 'min', 'sec', 'Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sept', 'Oct', 'Nov', 'Dec'\
                                 'January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December',
                                 'Sunday', 'Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday',
                                 'Sun', 'Mon', 'Tues', 'Wed', 'Thur', 'Fri', 'Sat']
        for remove_candidate in remove_candidates:
            string = re.sub(remove_candidate, '', string)
        if ':' in string or '::' in string or '%' in string:
            string = ''
        return string
    
        
    def get_number_free_screen(self, prefix=''):
        """
        Get a text description of current state
        """

        enabled_view_ids = []
        for view_dict in self.views:
            if self.__safe_dict_get(view_dict, 'visible') and \
                self.__safe_dict_get(view_dict, 'resource_id') not in \
               ['android:id/navigationBarBackground',
                'android:id/statusBarBackground']:
                enabled_view_ids.append(view_dict['temp_id'])
        
        text_frame = "<p id=@ class='&'>#</p>"
        btn_frame = "<button id=@ class='&' checked=$>#</button>"
        input_frame = "<input id=@ class='&' >#</input>"
        scroll_down_frame = "<div id=@ class='scroller'>scroll down</div>"
        scroll_up_frame = "<div id=@ class='scroller'>scroll up</div>"

        view_descs = []
        available_actions = []
        for view_id in enabled_view_ids:
            view = self.views[view_id]
            clickable = self._get_self_ancestors_property(view, 'clickable')
            scrollable = self.__safe_dict_get(view, 'scrollable')
            checkable = self._get_self_ancestors_property(view, 'checkable')
            long_clickable = self._get_self_ancestors_property(view, 'long_clickable')
            editable = self.__safe_dict_get(view, 'editable')
            actionable = clickable or scrollable or checkable or long_clickable or editable
            checked = self.__safe_dict_get(view, 'checked', default=False)
            selected = self.__safe_dict_get(view, 'selected', default=False)
            content_description = self.__safe_dict_get(view, 'content_description', default='')
            view_text = self.__safe_dict_get(view, 'text', default='')
            view_class = self.__safe_dict_get(view, 'class').split('.')[-1]
            if not content_description and not view_text and not scrollable:
                continue

            content_description = self._remove_date_and_date(content_description)
            view_text = self._remove_date_and_date(view_text)
            if editable:
                view_desc = input_frame.replace('@', str(len(view_descs))).replace('#', view_text)
                if content_description:
                    view_desc = view_desc.replace('&', content_description)
                else:
                    view_desc = view_desc.replace(" class='&'", "")
                view_descs.append(view_desc)
                available_actions.append(SetTextEvent(view=view, text='HelloWorld'))
            elif (clickable or checkable or long_clickable):
                
                view_desc = btn_frame.replace('@', str(len(view_descs))).replace('#', view_text).replace('$', str(checked or selected))
                if content_description:
                    view_desc = view_desc.replace('&', content_description)
                else:
                    view_desc = view_desc.replace(" class='&'", "")
                view_descs.append(view_desc)

                available_actions.append(TouchEvent(view=view))
            elif scrollable:
                view_descs.append(scroll_up_frame.replace('@', str(len(view_descs))))
                available_actions.append(ScrollEvent(view=view, direction='UP'))
                view_descs.append(scroll_down_frame.replace('@', str(len(view_descs))))
                available_actions.append(ScrollEvent(view=view, direction='DOWN'))
            else:
                view_desc = text_frame.replace('@', str(len(view_descs))).replace('#', view_text)

                if content_description:
                    view_desc = view_desc.replace('&', content_description)
                else:
                    view_desc = view_desc.replace(" class='&'", "")
                view_descs.append(view_desc)

                available_actions.append(TouchEvent(view=view))
        view_descs.append(f"<button id={len(view_descs)} class='ImageButton'>go back</button>")
        available_actions.append(KeyEvent(name='BACK'))
        state_desc = prefix
        state_desc += '\n '.join(view_descs)
        
        views_without_id = self._remove_view_ids(view_descs)

        return state_desc
    
    def get_scrollable_views(self):
        scrollable_views = []
        enabled_view_ids = []
        for view_dict in self.views:
            if self.__safe_dict_get(view_dict, 'visible') and \
                self.__safe_dict_get(view_dict, 'resource_id') not in \
               ['android:id/navigationBarBackground',
                'android:id/statusBarBackground']:
                enabled_view_ids.append(view_dict['temp_id'])
        for view_id in enabled_view_ids:
            view = self.views[view_id]
            scrollable = self.__safe_dict_get(view, 'scrollable')

            clickable = self._get_self_ancestors_property(view, 'clickable')
            scrollable = self.__safe_dict_get(view, 'scrollable')
            checkable = self._get_self_ancestors_property(view, 'checkable')
            long_clickable = self._get_self_ancestors_property(view, 'long_clickable')
            editable = self.__safe_dict_get(view, 'editable')

            if scrollable and not clickable and not checkable and not long_clickable and not editable:
                scrollable_views.append(view)
        return scrollable_views

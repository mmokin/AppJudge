#!/usr/bin/env python3
"""Navigation depth, choice complexity and input-burden heuristics."""

import os
import xml.etree.ElementTree as ET
from typing import Dict, List, Any, Tuple
import networkx as nx
from collections import defaultdict
from .config import get_config


class CognitiveLoadMetric:
    """Analyzes cognitive load factors across the app."""
    
    def __init__(self):
        self.name = "Cognitive Load Management"
        self.description = "Navigation depth, choice complexity, and input burden"
        self.config = get_config()['cognitive']
        
        self.thresholds = {
            'max_depth': self.config['max_ok_path_depth'],           # 20 - interaction cost
            'choice_threshold': self.config['choice_complex_threshold'], # 9 - Miller's 7±2 upper bound
            'input_threshold': self.config['input_burden_threshold']     # 2 - form burden
        }
        
        self.research_backing = [
            {
                'study': 'Hick (1952), Hyman (1953)',
                'finding': 'Decision time increases with number and complexity of choices (Hick-Hyman law)',
                'source': 'Quarterly Journal of Experimental Psychology'
            },
            {
                'study': 'Miller (1956)',
                'finding': 'Working memory capacity limited to 7±2 items',
                'source': 'Psychological Review - The Magical Number Seven'
            },
            {
                'study': 'ISO 9241-110:2020',
                'finding': 'Suitability for the task and self-descriptiveness principles support minimizing cognitive load',
                'source': 'International Organization for Standardization'
            }
        ]
        self.nhs_alignment = "NHS Digital Standards for usability and accessibility"
    
    def analyze(self, screenshots: List[Dict], utg_data: Dict, xml_data: Dict[str, Dict], **kwargs) -> Dict[str, Any]:
        """
        Analyze cognitive load factors.
        
        Args:
            screenshots: List of screenshot dictionaries
            utg_data: UI Transition Graph data
            xml_data: Dictionary of XML data by state_str
            
        Returns:
            Dict containing metric results
        """
        if not screenshots:
            return self._empty_result("No screenshots available")
        
        depth_analysis = self._analyze_navigation_depth(utg_data)
        
        choice_analysis = self._analyze_choice_complexity(xml_data)
        
        input_analysis = self._analyze_input_burden(xml_data)
        
        depth_score = self._calculate_depth_score(depth_analysis)
        choice_score = self._calculate_choice_score(choice_analysis)
        input_score = self._calculate_input_score(input_analysis)
        
        weights = self.config['weights']
        combined_score = (
            depth_score * weights['depth'] + 
            choice_score * weights['choice'] + 
            input_score * weights['input']
        )
        
        depth_pass = depth_analysis['max_depth'] <= self.thresholds['max_depth']
        choice_pass = choice_analysis['screens_over_threshold'] == 0
        input_pass = input_analysis['screens_over_threshold'] == 0
        
        passed = depth_pass and choice_pass and input_pass
        
        if passed:
            status = 'pass'
        elif combined_score >= 60:
            status = 'warning'
        else:
            status = 'fail'
        
        recommendations = []
        
        if not depth_pass:
            recommendations.append(
                f"Navigation depth ({depth_analysis['max_depth']} screens) exceeds App Judge target of {self.thresholds['max_depth']}. "
                "Consider flattening navigation hierarchy to reduce interaction cost."
            )
        
        if not choice_pass:
            recommendations.append(
                f"{choice_analysis['screens_over_threshold']} screens have >{self.thresholds['choice_threshold']} interactive elements. "
                f"Based on Miller's 7±2 principle and Hick-Hyman law, consider reducing choices to improve decision-making."
            )
        
        if not input_pass:
            recommendations.append(
                f"{input_analysis['screens_over_threshold']} screens have >{self.thresholds['input_threshold']} text input fields. "
                "Consider breaking forms into smaller steps to reduce cognitive burden."
            )
        
        return {
            'name': self.name,
            'score': round(combined_score, 1),
            'passed': passed,
            'status': status,
            'threshold': 'App Judge heuristic targets based on cognitive psychology principles',
            'details': {
                'navigation_depth': {
                    'max_depth': depth_analysis['max_depth'],
                    'average_depth': round(depth_analysis['avg_depth'], 1),
                    'target': self.thresholds['max_depth'],
                    'passed': depth_pass,
                    'score': round(depth_score, 1),
                    'principle': 'Interaction cost literature'
                },
                'choice_complexity': {
                    'screens_over_threshold': choice_analysis['screens_over_threshold'],
                    'screens_analyzed': choice_analysis['screens_analyzed'],
                    'threshold': self.thresholds['choice_threshold'],
                    'passed': choice_pass,
                    'score': round(choice_score, 1),
                    'principle': 'Miller\'s 7±2 and Hick-Hyman law'
                },
                'input_burden': {
                    'screens_over_threshold': input_analysis['screens_over_threshold'],
                    'total_input_fields': input_analysis['total_fields'],
                    'screens_with_inputs': input_analysis['screens_with_inputs'],
                    'threshold': self.thresholds['input_threshold'],
                    'passed': input_pass,
                    'score': round(input_score, 1),
                    'principle': 'Form design best practices'
                }
            },
            'research_backing': self.research_backing,
            'nhs_alignment': self.nhs_alignment,
            'recommendations': recommendations,
            'description': self._generate_description(combined_score, passed)
        }
    
    def _analyze_navigation_depth(self, utg_data: Dict) -> Dict[str, Any]:
        """Analyze navigation depth complexity."""
        if not utg_data:
            return {
                'max_depth': 0,
                'avg_depth': 0,
                'depth_distribution': {}
            }
        
        G = nx.DiGraph()
        nodes = utg_data.get('nodes', [])
        edges = utg_data.get('edges', [])
        
        for node in nodes:
            if not node.get('is_outside_app', False):
                G.add_node(node['id'])
        
        for edge in edges:
            if edge['from'] in G and edge['to'] in G:
                G.add_edge(edge['from'], edge['to'])
        
        entry_nodes = []
        for node in nodes:
            if node.get('activity', '').endswith('MainActivity') and not node.get('is_outside_app', False):
                entry_nodes.append(node['id'])
        
        if not entry_nodes and nodes:
            for node in nodes:
                if not node.get('is_outside_app', False):
                    entry_nodes = [node['id']]
                    break
        
        depths = []
        max_depth = 0
        
        for entry in entry_nodes:
            try:
                lengths = nx.single_source_shortest_path_length(G, entry, cutoff=self.config.get('max_search_depth', 50))
                for target, length in lengths.items():
                    depths.append(length)
                    max_depth = max(max_depth, length)
            except:
                continue
        
        depth_distribution = defaultdict(int)
        for d in depths:
            depth_distribution[d] += 1
        
        return {
            'max_depth': max_depth,
            'avg_depth': sum(depths) / len(depths) if depths else 0,
            'depth_distribution': dict(depth_distribution)
        }
    
    def _analyze_choice_complexity(self, xml_data: Dict[str, Dict]) -> Dict[str, Any]:
        """Analyze the number of interactive elements on each screen."""
        screens_over_threshold = 0
        screens_analyzed = len(xml_data)
        choice_distribution = []
        
        for state_str, xml_info in xml_data.items():
            try:
                root = ET.fromstring(xml_info['content'])
                
                # Count interactive elements
                interactive_count = 0
                for elem in root.iter():
                    # Count clickable elements
                    if elem.get('clickable') == 'true':
                        # Filter out system UI elements
                        resource_id = elem.get('resource-id', '')
                        if not any(sys in resource_id for sys in ['android:id/', 'systemui']):
                            interactive_count += 1
                    
                    # Also count focusable elements that might be interactive
                    elif elem.get('focusable') == 'true' and elem.get('class', '').endswith(('Button', 'ImageButton')):
                        interactive_count += 1
                
                choice_distribution.append(interactive_count)
                
                # Check against threshold
                if interactive_count > self.thresholds['choice_threshold']:
                    screens_over_threshold += 1
            
            except Exception as e:
                print(f"Error analyzing choices in {state_str}: {e}")
        
        return {
            'screens_over_threshold': screens_over_threshold,
            'screens_analyzed': screens_analyzed,
            'choice_distribution': choice_distribution
        }
    
    def _analyze_input_burden(self, xml_data: Dict[str, Dict]) -> Dict[str, Any]:
        """Analyze text input burden across screens."""
        screens_over_threshold = 0
        total_fields = 0
        screens_with_inputs = 0
        
        for state_str, xml_info in xml_data.items():
            try:
                root = ET.fromstring(xml_info['content'])
                
                # Count text input fields
                input_fields = 0
                for elem in root.iter():
                    class_name = elem.get('class', '')
                    # Look for EditText or other input elements
                    if 'EditText' in class_name or 'TextInput' in class_name:
                        input_fields += 1
                
                if input_fields > 0:
                    screens_with_inputs += 1
                    total_fields += input_fields
                    
                    # Check against threshold
                    if input_fields > self.thresholds['input_threshold']:
                        screens_over_threshold += 1
            
            except Exception as e:
                print(f"Error analyzing input fields in {state_str}: {e}")
        
        input_distribution = []
        for state_str, xml_info in xml_data.items():
            try:
                root = ET.fromstring(xml_info['content'])
                count = sum(1 for elem in root.iter() if 'EditText' in elem.get('class', ''))
                input_distribution.append(count)
            except:
                input_distribution.append(0)
        
        return {
            'screens_over_threshold': screens_over_threshold,
            'total_fields': total_fields,
            'screens_with_inputs': screens_with_inputs,
            'input_distribution': input_distribution
        }
    
    def _calculate_depth_score(self, analysis: Dict) -> float:
        """Calculate score for navigation depth using configured parameters."""
        max_depth = analysis['max_depth']
        perfect_threshold = self.config.get('depth_perfect_threshold', 10)  # 10
        zero_threshold = self.config.get('depth_zero_threshold', 30)      # 30
        penalty_rate = self.config.get('depth_penalty_rate', 5)          # 5
        
        if max_depth <= perfect_threshold:
            return 100
        elif max_depth >= zero_threshold:
            return 0
        else:
            # Linear penalty between thresholds
            return max(0, 100 - penalty_rate * (max_depth - perfect_threshold))
    
    def _calculate_choice_score(self, analysis: Dict) -> float:
        """Calculate score for choice complexity based on screens over threshold."""
        screens_over = analysis['screens_over_threshold']
        total_screens = analysis['screens_analyzed']
        
        if total_screens == 0:
            return 100
        
        # Percentage of compliant screens
        compliant_ratio = (total_screens - screens_over) / total_screens
        return compliant_ratio * 100
    
    def _calculate_input_score(self, analysis: Dict) -> float:
        """Calculate score for input burden based on screens over threshold."""
        screens_over = analysis['screens_over_threshold']
        total_screens = len(analysis.get('input_distribution', []))
        
        if total_screens == 0:
            return 100
        
        # Percentage of compliant screens
        compliant_ratio = (total_screens - screens_over) / total_screens
        return compliant_ratio * 100
    
    def _generate_description(self, score: float, passed: bool) -> str:
        """Generate human-readable description."""
        if passed:
            return (
                f"Excellent cognitive load management with score of {score:.1f}. "
                "Navigation, choices, and input requirements are well-balanced for vulnerable users."
            )
        elif score >= 60:
            return (
                f"Moderate cognitive load with score of {score:.1f}. "
                "Some aspects may overwhelm users under stress. See recommendations."
            )
        else:
            return (
                f"Poor cognitive load management with score of {score:.1f}. "
                "App structure likely to overwhelm vulnerable users, reducing completion rates."
            )
    
    def _empty_result(self, reason: str) -> Dict[str, Any]:
        """Return empty result when analysis cannot be performed."""
        return {
            'name': self.name,
            'score': 0,
            'passed': False,
            'status': 'error',
            'error': reason,
            'threshold': 'App Judge heuristic targets',
            'research_backing': self.research_backing,
            'nhs_alignment': self.nhs_alignment
        }

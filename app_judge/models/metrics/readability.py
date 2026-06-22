#!/usr/bin/env python3
"""WCAG contrast and readability checks."""

import os
import xml.etree.ElementTree as ET
from typing import Dict, List, Any, Tuple, Optional
from ..color_analysis import (
    extract_dominant_colors, 
    extract_text_colors,
    check_wcag_compliance,
    calculate_contrast_ratio
)
from .config import get_config


class ReadabilityMetric:
    """Analyzes text contrast and readability compliance per WCAG standards."""
    
    def __init__(self):
        self.name = "Contrast & Readability Compliance"
        self.description = "WCAG contrast ratio assessment targeting AAA for vulnerable users"
        self.config = get_config()['readability']
        
        self.thresholds = self.config['quality_bands']
        
        self.research_backing = [
            {
                'study': 'W3C WCAG 2.1',
                'finding': 'SC 1.4.3 (AA) requires 4.5:1 contrast; SC 1.4.6 (AAA) requires 7:1 for normal text',
                'source': 'Web Content Accessibility Guidelines'
            },
            {
                'study': 'Rello & Baeza-Yates (2013)',
                'finding': '42% more reading errors with poor contrast in dyslexic users',
                'source': 'W4A Conference Proceedings'
            },
            {
                'study': 'Mental health context',
                'finding': 'Cognitive fog and concentration difficulties make AAA compliance critical',
                'source': 'Clinical best practices for vulnerable populations'
            }
        ]
        self.nhs_alignment = "NHS Accessibility Guidelines mandatory requirement"
    
    def analyze(self, screenshots: List[Dict], xml_data: Dict[str, Dict], **kwargs) -> Dict[str, Any]:
        """
        Analyze contrast and readability across screenshots.
        
        Args:
            screenshots: List of screenshot dictionaries
            xml_data: Dictionary of XML data by state_str
            
        Returns:
            Dict containing metric results
        """
        if not screenshots:
            return self._empty_result("No screenshots available")
        
        all_contrast_checks = []
        screen_results = []
        
        for screenshot in screenshots:
            contrast_checks = extract_text_colors(screenshot['path'])
            
            state_str = screenshot.get('state_str', '')
            if state_str in xml_data:
                xml_checks = self._analyze_xml_contrast(
                    screenshot['path'],
                    xml_data[state_str]['content']
                )
                contrast_checks.extend(xml_checks)
            
            if contrast_checks:
                screen_result = self._analyze_screen_contrast(contrast_checks)
                screen_result['screenshot'] = os.path.basename(screenshot['path'])
                screen_results.append(screen_result)
                all_contrast_checks.extend(contrast_checks)
        
        if not all_contrast_checks:
            return self._empty_result("Could not extract text/background colors")
        
        total_checks = len(all_contrast_checks)
        aaa_compliant = sum(1 for check in all_contrast_checks 
                           if check['contrast_result'].get('wcag_aaa_normal', False))
        aa_compliant = sum(1 for check in all_contrast_checks 
                          if check['contrast_result'].get('wcag_aa_normal', False))
        
        aaa_compliance_rate = (aaa_compliant / total_checks) * 100
        aa_compliance_rate = (aa_compliant / total_checks) * 100
        
        passed = aaa_compliance_rate >= self.thresholds['excellent']  # 90% threshold
        status = 'pass' if passed else 'warning' if aaa_compliance_rate >= self.thresholds['good'] else 'fail'
        
        worst_contrasts = sorted(
            all_contrast_checks,
            key=lambda x: x['contrast_result']['ratio']
        )[:5]
        
        recommendations = []
        if not passed:
            recommendations.append(
                f"Improve text contrast to achieve {self.thresholds['excellent']}% "
                f"WCAG AAA compliance (current: {aaa_compliance_rate:.1f}%)"
            )
            
            if aaa_compliance_rate < 50:
                recommendations.append(
                    "Many text elements have insufficient contrast. "
                    "Ensure all text has at least 7:1 contrast ratio."
                )
            
            for check in worst_contrasts:
                if check['contrast_result']['ratio'] < 4.5:
                    recommendations.append(
                        f"Critical: Element has only {check['contrast_result']['ratio']:.1f}:1 "
                        "contrast ratio (minimum 4.5:1 for AA, 7:1 for AAA)"
                    )
        
        return {
            'name': self.name,
            'score': round(aaa_compliance_rate, 1),
            'passed': passed,
            'status': status,
            'threshold': f"{self.thresholds['excellent']}% AAA compliance (App Judge quality target)",
            'details': {
                'aaa_compliance_rate': round(aaa_compliance_rate, 1),
                'aa_compliance_rate': round(aa_compliance_rate, 1),
                'total_elements_checked': total_checks,
                'aaa_compliant_count': aaa_compliant,
                'aa_compliant_count': aa_compliant,
                'screens_analyzed': len(screen_results),
                'worst_contrasts': [
                    {
                        'ratio': check['contrast_result']['ratio'],
                        'wcag_aa': check['contrast_result'].get('wcag_aa_normal', False),
                        'wcag_aaa': check['contrast_result'].get('wcag_aaa_normal', False)
                    }
                    for check in worst_contrasts
                ],
                'screen_results': screen_results[:10]  # Top 10 screens
            },
            'research_backing': self.research_backing,
            'nhs_alignment': self.nhs_alignment,
            'recommendations': recommendations,
            'description': self._generate_description(aaa_compliance_rate, aa_compliance_rate)
        }
    
    def _analyze_xml_contrast(self, screenshot_path: str, xml_content: str) -> List[Dict]:
        """Estimate contrast using XML text elements and screenshot colours."""
        contrast_checks = []
        
        try:
            root = ET.fromstring(xml_content)
            
            colors = extract_dominant_colors(screenshot_path, n_colors=8)
            if not colors:
                return contrast_checks
            
            colors.sort(key=lambda c: sum(c['rgb']) / 3)
            likely_bg = colors[-1]  # Lightest as background
            likely_dark_bg = colors[0]  # Darkest as alternative background
            
            text_elements = []
            for elem in root.iter():
                if elem.get('text') or elem.get('content-desc'):
                    text_elements.append(elem)
            
            for i, elem in enumerate(text_elements[:10]):  # Limit to 10 elements
                contrast_result = check_wcag_compliance(
                    calculate_contrast_ratio([0, 0, 0], likely_bg['rgb'])
                )
                
                contrast_checks.append({
                    'element_id': f'xml_text_{i}',
                    'fg_color': {'rgb': [0, 0, 0], 'hex': '#000000'},
                    'bg_color': likely_bg,
                    'contrast_result': contrast_result
                })
                
                # Also check light text on dark background scenario
                if sum(likely_dark_bg['rgb']) / 3 < 128:  # Is actually dark
                    contrast_result_inv = check_wcag_compliance(
                        calculate_contrast_ratio([255, 255, 255], likely_dark_bg['rgb'])
                    )
                    
                    contrast_checks.append({
                        'element_id': f'xml_text_inv_{i}',
                        'fg_color': {'rgb': [255, 255, 255], 'hex': '#FFFFFF'},
                        'bg_color': likely_dark_bg,
                        'contrast_result': contrast_result_inv
                    })
            
        except Exception as e:
            print(f"Error analyzing XML contrast: {e}")
        
        return contrast_checks
    
    def _analyze_screen_contrast(self, contrast_checks: List[Dict]) -> Dict[str, Any]:
        """Analyze contrast results for a single screen."""
        total = len(contrast_checks)
        aaa_count = sum(1 for c in contrast_checks if c['contrast_result'].get('wcag_aaa_normal', False))
        aa_count = sum(1 for c in contrast_checks if c['contrast_result'].get('wcag_aa_normal', False))
        
        return {
            'total_checks': total,
            'aaa_compliant': aaa_count,
            'aa_compliant': aa_count,
            'aaa_rate': (aaa_count / total * 100) if total > 0 else 0,
            'aa_rate': (aa_count / total * 100) if total > 0 else 0,
            'avg_ratio': sum(c['contrast_result']['ratio'] for c in contrast_checks) / total if total > 0 else 0
        }
    
    def _generate_description(self, aaa_rate: float, aa_rate: float) -> str:
        """Generate human-readable description."""
        if aaa_rate >= self.thresholds['excellent']:
            return (
                f"Excellent readability with {aaa_rate:.1f}% WCAG AAA compliance. "
                "Text is highly readable for users with concentration difficulties."
            )
        elif aaa_rate >= self.thresholds['good']:
            return (
                f"Good readability with {aaa_rate:.1f}% WCAG AAA compliance. "
                "Most text is readable but some elements need improvement."
            )
        elif aa_rate >= 90:
            return (
                f"Acceptable readability with {aa_rate:.1f}% WCAG AA compliance, "
                f"but only {aaa_rate:.1f}% AAA. Consider improving contrast for "
                "users with depression-related concentration issues."
            )
        else:
            return (
                f"Poor readability with only {aaa_rate:.1f}% WCAG AAA compliance. "
                "Many users with mental health conditions will struggle to read content."
            )
    
    def _empty_result(self, reason: str) -> Dict[str, Any]:
        """Return empty result when analysis cannot be performed."""
        return {
            'name': self.name,
            'score': 0,
            'passed': False,
            'status': 'error',
            'error': reason,
            'threshold': f"{self.thresholds['excellent']}% AAA compliance (App Judge quality target)",
            'research_backing': self.research_backing,
            'nhs_alignment': self.nhs_alignment
        }

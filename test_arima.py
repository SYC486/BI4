#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
ARIMA预测功能测试脚本
"""

import os
import sys
import json
from datetime import datetime

# 添加当前目录到Python路径
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

def test_arima_prediction():
    """测试ARIMA预测功能"""
    try:
        from predictive_maintenance import ARIMAPredictiveMaintenance
        
        print("=== ARIMA预测功能测试 ===")
        
        # 创建模型目录
        model_dir = os.path.join(os.path.dirname(__file__), 'models')
        os.makedirs(model_dir, exist_ok=True)
        
        # 创建模拟数据库会话和日志器
        class MockDBSession:
            def commit(self):
                pass
            def rollback(self):
                pass
        
        class MockLogger:
            def info(self, msg):
                print(f"[INFO] {msg}")
            def error(self, msg):
                print(f"[ERROR] {msg}")
            def warning(self, msg):
                print(f"[WARNING] {msg}")
        
        # 创建预测器实例
        predictor = ARIMAPredictiveMaintenance(
            model_dir=model_dir,
            db_session=MockDBSession(),
            logger=MockLogger(),
            forecast_steps=5
        )
        
        print("\n1. 测试模拟数据生成...")
        # 测试模拟数据生成
        synthetic_data = predictor._generate_synthetic_data('EQP-001', 'temperature', days=7)
        print(f"生成了 {len(synthetic_data)} 个数据点")
        print(f"数据范围: {synthetic_data['value'].min():.2f} - {synthetic_data['value'].max():.2f}")
        
        print("\n2. 测试ARIMA模型训练...")
        # 测试模型训练
        model = predictor._train_arima_model('EQP-001', 'temperature', synthetic_data)
        if model:
            print(f"模型训练成功，参数: {model.model.order}")
            print(f"AIC: {model.aic:.2f}")
        else:
            print("模型训练失败")
            return False
        
        print("\n3. 测试参数预测...")
        # 测试预测
        result = predictor.predict_equipment_parameters('EQP-001', 'temperature')
        if result:
            print(f"预测成功，生成了 {len(result['forecast_values'])} 个预测值")
            print(f"预测值范围: {min(result['forecast_values']):.2f} - {max(result['forecast_values']):.2f}")
            print(f"异常检测: {result['anomaly_detected']}")
            if result['anomaly_detected']:
                print(f"异常索引: {result['anomaly_indices']}")
            print(f"模型信息: {result['model_info']}")
        else:
            print("预测失败")
            return False
        
        print("\n4. 测试模型性能获取...")
        # 测试模型性能
        performance = predictor.get_model_performance('EQP-001', 'temperature')
        if performance:
            print(f"模型性能: {performance}")
        else:
            print("获取模型性能失败")
        
        print("\n5. 测试压力预测...")
        # 测试压力预测
        pressure_result = predictor.predict_equipment_parameters('EQP-001', 'pressure')
        if pressure_result:
            print(f"压力预测成功，生成了 {len(pressure_result['forecast_values'])} 个预测值")
            print(f"压力预测值范围: {min(pressure_result['forecast_values']):.2f} - {max(pressure_result['forecast_values']):.2f}")
        else:
            print("压力预测失败")
        
        print("\n=== 测试完成 ===")
        return True
        
    except Exception as e:
        print(f"测试失败: {str(e)}")
        import traceback
        traceback.print_exc()
        return False

def test_model_management():
    """测试模型管理功能"""
    try:
        from predictive_maintenance import ARIMAPredictiveMaintenance
        
        print("\n=== 模型管理功能测试 ===")
        
        model_dir = os.path.join(os.path.dirname(__file__), 'models')
        
        class MockDBSession:
            def commit(self):
                pass
            def rollback(self):
                pass
        
        class MockLogger:
            def info(self, msg):
                print(f"[INFO] {msg}")
            def error(self, msg):
                print(f"[ERROR] {msg}")
            def warning(self, msg):
                print(f"[WARNING] {msg}")
        
        predictor = ARIMAPredictiveMaintenance(
            model_dir=model_dir,
            db_session=MockDBSession(),
            logger=MockLogger(),
            forecast_steps=5
        )
        
        print("1. 测试模型加载/训练...")
        model = predictor._load_or_train_model('EQP-002', 'temperature')
        if model:
            print("模型加载/训练成功")
        else:
            print("模型加载/训练失败")
        
        print("2. 测试重新训练判断...")
        should_retrain = predictor._should_retrain('EQP-002', 'temperature')
        print(f"是否需要重新训练: {should_retrain}")
        
        print("3. 测试模型清理...")
        predictor.cleanup_old_models(days=0)  # 清理所有旧模型
        print("模型清理完成")
        
        return True
        
    except Exception as e:
        print(f"模型管理测试失败: {str(e)}")
        return False

if __name__ == "__main__":
    print("开始ARIMA功能测试...")
    
    # 测试基本预测功能
    success1 = test_arima_prediction()
    
    # 测试模型管理功能
    success2 = test_model_management()
    
    if success1 and success2:
        print("\n🎉 所有测试通过！ARIMA功能正常工作。")
    else:
        print("\n❌ 部分测试失败，请检查错误信息。")

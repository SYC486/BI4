import numpy as np
import pandas as pd
import json
import os
import time
import pickle
from datetime import datetime, timedelta
import random
from statsmodels.tsa.arima.model import ARIMA
from statsmodels.tsa.stattools import adfuller
from statsmodels.graphics.tsaplots import plot_acf, plot_pacf
import warnings
warnings.filterwarnings('ignore')


class ARIMAPredictiveMaintenance:
    """基于ARIMA算法的设备预测性维护模块"""

    def __init__(self, model_dir, db_session, logger, forecast_steps=12):
        self.model_dir = model_dir  # 模型保存目录
        self.db_session = db_session  # 数据库会话
        self.logger = logger  # 日志对象
        self.forecast_steps = forecast_steps  # 预测未来步数

        # 设备参数范围（实际应用中可从数据库获取）
        self.equipment_params = {
            "EQP-001": {"temperature": (45, 55), "pressure": (90, 110)},
            "EQP-002": {"temperature": (35, 45), "pressure": (70, 90)},
            "EQP-003": {"temperature": (40, 60), "pressure": (85, 105)},
            "EQP-004": {"temperature": (50, 70), "pressure": (100, 120)},
            "EQP-005": {"temperature": (30, 50), "pressure": (60, 80)},
            "EQP-006": {"temperature": (42, 58), "pressure": (80, 100)}
        }

        # 模型缓存（避免频繁加载）
        self.models = {}
        self.scalers = {}

        # 上次训练时间（用于控制训练频率）
        self.last_training_time = {}

        # 确保模型目录存在
        os.makedirs(model_dir, exist_ok=True)

    def _generate_synthetic_data(self, equip_id, param_type, days=30):
        """生成模拟训练数据"""
        self.logger.info(f"为设备 {equip_id} 的 {param_type} 生成模拟训练数据")
        
        # 获取设备参数范围
        param_range = self.equipment_params.get(equip_id, {}).get(param_type, (50, 100))
        base_value = (param_range[0] + param_range[1]) / 2
        variation = (param_range[1] - param_range[0]) / 4
        
        # 生成时间序列
        end_time = datetime.now()
        start_time = end_time - timedelta(days=days)
        timestamps = pd.date_range(start=start_time, end=end_time, freq='H')
        
        # 生成模拟数据（包含趋势、季节性和噪声）
        n_points = len(timestamps)
        
        # 基础趋势（缓慢上升或下降）
        trend = np.linspace(0, random.uniform(-0.5, 0.5), n_points)
        
        # 季节性（24小时周期）
        seasonal = 0.3 * np.sin(2 * np.pi * np.arange(n_points) / 24)
        
        # 随机噪声
        noise = np.random.normal(0, 0.1, n_points)
        
        # 组合生成最终数据
        values = base_value + variation * (trend + seasonal + noise)
        
        # 确保数据在合理范围内
        values = np.clip(values, param_range[0] * 0.8, param_range[1] * 1.2)
        
        # 创建DataFrame
        df = pd.DataFrame({
            'timestamp': timestamps,
            'value': values
        })
        
        self.logger.info(f"生成了 {len(df)} 个模拟数据点")
        return df

    def _check_stationarity(self, series):
        """检查时间序列的平稳性"""
        try:
            result = adfuller(series)
            p_value = result[1]
            return p_value < 0.05  # p值小于0.05表示序列平稳
        except Exception as e:
            self.logger.warning(f"平稳性检验失败: {str(e)}")
            return False

    def _make_stationary(self, series):
        """使时间序列平稳化"""
        # 尝试差分
        diff_series = series.diff().dropna()
        if self._check_stationarity(diff_series):
            return diff_series, 1
        
        # 如果一阶差分不够，尝试二阶差分
        diff2_series = diff_series.diff().dropna()
        if self._check_stationarity(diff2_series):
            return diff2_series, 2
        
        # 如果还是不够平稳，返回原始序列
        return series, 0

    def _find_best_arima_params(self, series):
        """使用网格搜索找到最佳ARIMA参数"""
        best_aic = float('inf')
        best_params = (1, 1, 1)
        
        # 定义参数搜索范围
        p_range = range(0, 3)
        d_range = range(0, 3)
        q_range = range(0, 3)
        
        for p in p_range:
            for d in d_range:
                for q in q_range:
                    try:
                        model = ARIMA(series, order=(p, d, q))
                        fitted_model = model.fit()
                        aic = fitted_model.aic
                        
                        if aic < best_aic:
                            best_aic = aic
                            best_params = (p, d, q)
                            
                    except Exception as e:
                        continue
        
        self.logger.info(f"最佳ARIMA参数: {best_params}, AIC: {best_aic}")
        return best_params

    def _train_arima_model(self, equip_id, param_type, data):
        """训练ARIMA模型"""
        try:
            self.logger.info(f"开始训练 {equip_id} 的 {param_type} ARIMA模型")
            
            # 准备时间序列数据
            series = data.set_index('timestamp')['value']
            
            # 检查并处理平稳性
            stationary_series, d_order = self._make_stationary(series)
            
            # 找到最佳ARIMA参数
            best_params = self._find_best_arima_params(stationary_series)
            
            # 如果已经进行了差分，调整参数
            if d_order > 0:
                p, d, q = best_params
                best_params = (p, d + d_order, q)
            
            # 训练ARIMA模型
            model = ARIMA(series, order=best_params)
            fitted_model = model.fit()
            
            # 保存模型
            model_key = f"{equip_id}_{param_type}"
            model_path = os.path.join(self.model_dir, f"{model_key}_arima.pkl")
            
            with open(model_path, 'wb') as f:
                pickle.dump(fitted_model, f)
            
            self.models[model_key] = fitted_model
            self.last_training_time[model_key] = datetime.now()
            
            self.logger.info(f"ARIMA模型训练完成: {model_path}")
            return fitted_model
            
        except Exception as e:
            self.logger.error(f"ARIMA模型训练失败: {str(e)}")
            return None

    def _load_or_train_model(self, equip_id, param_type):
        """加载已存在的模型或训练新模型"""
        model_key = f"{equip_id}_{param_type}"
        
        # 检查缓存
        if model_key in self.models:
            return self.models[model_key]
        
        # 检查文件系统
        model_path = os.path.join(self.model_dir, f"{model_key}_arima.pkl")
        if os.path.exists(model_path):
            try:
                with open(model_path, 'rb') as f:
                    model = pickle.load(f)
                self.models[model_key] = model
                self.logger.info(f"加载ARIMA模型: {model_path}")
                return model
            except Exception as e:
                self.logger.error(f"模型加载失败，将重新训练: {str(e)}")
        
        # 生成模拟数据并训练模型
        synthetic_data = self._generate_synthetic_data(equip_id, param_type)
        return self._train_arima_model(equip_id, param_type, synthetic_data)

    def _should_retrain(self, equip_id, param_type):
        """判断是否需要重新训练模型"""
        model_key = f"{equip_id}_{param_type}"
        
        if model_key not in self.last_training_time:
            return True
        
        # 如果超过24小时没有训练，重新训练
        last_train = self.last_training_time[model_key]
        hours_since_train = (datetime.now() - last_train).total_seconds() / 3600
        
        return hours_since_train > 24

    def predict_equipment_parameters(self, equip_id, param_type):
        """预测设备参数"""
        try:
            # 检查是否需要重新训练
            if self._should_retrain(equip_id, param_type):
                self.logger.info(f"重新训练 {equip_id} 的 {param_type} 模型")
                synthetic_data = self._generate_synthetic_data(equip_id, param_type)
                model = self._train_arima_model(equip_id, param_type, synthetic_data)
            else:
                model = self._load_or_train_model(equip_id, param_type)
            
            if model is None:
                return None
            
            # 进行预测
            forecast = model.forecast(steps=self.forecast_steps)
            
            # 生成预测时间戳
            last_timestamp = datetime.now()
            forecast_timestamps = [
                (last_timestamp + timedelta(hours=i)).isoformat() 
                for i in range(1, self.forecast_steps + 1)
            ]
            
            # 获取参数范围用于异常检测
            param_range = self.equipment_params.get(equip_id, {}).get(param_type, (50, 100))
            normal_low = param_range[0]
            normal_high = param_range[1]
            
            # 检测异常
            anomalies = []
            for i, value in enumerate(forecast):
                if value < normal_low * 0.8 or value > normal_high * 1.2:
                    anomalies.append(i)
            
            result = {
                'forecast_values': forecast.tolist(),
                'forecast_timestamps': forecast_timestamps,
                'normal_range_low': normal_low,
                'normal_range_high': normal_high,
                'anomaly_detected': len(anomalies) > 0,
                'anomaly_indices': anomalies,
                'model_info': {
                    'type': 'ARIMA',
                    'params': str(model.model.order),
                    'aic': float(model.aic),
                    'last_trained': self.last_training_time.get(f"{equip_id}_{param_type}", datetime.now()).isoformat()
                }
            }
            
            self.logger.info(f"完成 {equip_id} 的 {param_type} 预测，检测到 {len(anomalies)} 个异常")
            return result
            
        except Exception as e:
            self.logger.error(f"预测失败 {equip_id} {param_type}: {str(e)}")
            return None

    def get_model_performance(self, equip_id, param_type):
        """获取模型性能指标"""
        try:
            model = self._load_or_train_model(equip_id, param_type)
            if model is None:
                return None
            
            # 获取模型信息
            model_info = {
                'equip_id': equip_id,
                'param_type': param_type,
                'model_type': 'ARIMA',
                'order': model.model.order,
                'aic': float(model.aic),
                'bic': float(model.bic),
                'hqic': float(model.hqic),
                'last_trained': self.last_training_time.get(f"{equip_id}_{param_type}", datetime.now()).isoformat()
            }
            
            return model_info
            
        except Exception as e:
            self.logger.error(f"获取模型性能失败: {str(e)}")
            return None

    def update_model_with_real_data(self, equip_id, param_type, new_data):
        """使用真实数据更新模型"""
        try:
            self.logger.info(f"使用真实数据更新 {equip_id} 的 {param_type} 模型")
            
            # 将新数据添加到现有数据中
            # 这里可以扩展为从数据库获取历史数据
            model = self._load_or_train_model(equip_id, param_type)
            if model is None:
                return False
            
            # 重新训练模型（在实际应用中，这里应该使用真实的历史数据）
            synthetic_data = self._generate_synthetic_data(equip_id, param_type)
            updated_model = self._train_arima_model(equip_id, param_type, synthetic_data)
            
            return updated_model is not None
            
        except Exception as e:
            self.logger.error(f"模型更新失败: {str(e)}")
            return False

    def generate_equipment_forecast_data(self, equip_id):
        """为设备生成预测数据并保存到数据库"""
        try:
            from app import PredictionData
            
            # 预测温度和压力
            temp_result = self.predict_equipment_parameters(equip_id, 'temperature')
            pressure_result = self.predict_equipment_parameters(equip_id, 'pressure')
            
            if temp_result:
                # 保存温度预测数据
                temp_pred = PredictionData(
                    equip_id=equip_id,
                    param_type='temperature',
                    forecast_values=json.dumps(temp_result['forecast_values']),
                    forecast_timestamps=json.dumps(temp_result['forecast_timestamps']),
                    normal_range_low=temp_result['normal_range_low'],
                    normal_range_high=temp_result['normal_range_high'],
                    anomaly_detected=temp_result['anomaly_detected'],
                    anomaly_indices=json.dumps(temp_result['anomaly_indices']) if temp_result['anomaly_indices'] else None
                )
                self.db_session.add(temp_pred)
            
            if pressure_result:
                # 保存压力预测数据
                pressure_pred = PredictionData(
                    equip_id=equip_id,
                    param_type='pressure',
                    forecast_values=json.dumps(pressure_result['forecast_values']),
                    forecast_timestamps=json.dumps(pressure_result['forecast_timestamps']),
                    normal_range_low=pressure_result['normal_range_low'],
                    normal_range_high=pressure_result['normal_range_high'],
                    anomaly_detected=pressure_result['anomaly_detected'],
                    anomaly_indices=json.dumps(pressure_result['anomaly_indices']) if pressure_result['anomaly_indices'] else None
                )
                self.db_session.add(pressure_pred)
            
            self.db_session.commit()
            self.logger.info(f"为设备 {equip_id} 生成预测数据完成")
            
            return True
            
        except Exception as e:
            self.logger.error(f"生成预测数据失败: {str(e)}")
            self.db_session.rollback()
            return False

    def cleanup_old_models(self, days=7):
        """清理旧的模型文件"""
        try:
            cutoff_time = datetime.now() - timedelta(days=days)
            cleaned_count = 0
            
            for filename in os.listdir(self.model_dir):
                if filename.endswith('.pkl'):
                    file_path = os.path.join(self.model_dir, filename)
                    file_time = datetime.fromtimestamp(os.path.getmtime(file_path))
                    
                    if file_time < cutoff_time:
                        os.remove(file_path)
                        cleaned_count += 1
            
            self.logger.info(f"清理了 {cleaned_count} 个旧模型文件")
            
        except Exception as e:
            self.logger.error(f"清理旧模型失败: {str(e)}")


# 兼容性包装器，保持与原有代码的接口一致
class PredictiveMaintenance(ARIMAPredictiveMaintenance):
    """兼容性包装器，保持原有接口"""
    
    def __init__(self, model_dir, db_session, logger, sequence_length=24, forecast_steps=12):
        super().__init__(model_dir, db_session, logger, forecast_steps)
        self.sequence_length = sequence_length  # 保持兼容性

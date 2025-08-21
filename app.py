from flask import Flask, render_template, jsonify, request, g
from flask_sqlalchemy import SQLAlchemy
from datetime import datetime, timedelta
import threading
import time
import random
import requests
import json
import os
from enum import Enum
import logging
from logging.handlers import RotatingFileHandler

# 初始化Flask应用
app = Flask(__name__)
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///mes_dashboard.db?check_same_thread=False'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['JSON_SORT_KEYS'] = False

# 配置日志
handler = RotatingFileHandler('mes_system.log', maxBytes=1024 * 1024 * 5, backupCount=5)
handler.setFormatter(logging.Formatter('%(asctime)s - %(name)s - %(levelname)s - %(message)s'))
handler.setLevel(logging.INFO)
app.logger.addHandler(handler)
app.logger.setLevel(logging.INFO)

# 初始化数据库
db = SQLAlchemy(app)

# 企业微信配置 - 请根据实际情况修改
WECHAT_CONFIG = {
    "corpid": "wx740e5f53f9f10a0b",  # 企业ID
    "agentid": 1000075,  # 应用ID
    "secret": "nYmUOIZ5OLYBgAwteLlnjMfxTP2hLNCSxqsn5EYxuoI",  # 应用密钥
    "tousers": ["111884"],  # 接收消息的用户ID列表，如["user1", "user2"]
    "token_expires_in": 7200  # 令牌有效期（秒）
}

# 配置产线和设备信息
PRODUCTION_LINES = ["L1", "L2", "L3", "L4"]  # 产线列表
EQUIPMENT_IDS = ["EQP-001", "EQP-002", "EQP-003", "EQP-004", "EQP-005", "EQP-006"]


# 预警状态枚举
class AlertStatus(Enum):
    NEW = "new"
    PROCESSING = "processing"
    RESOLVED = "resolved"


# 预警处理日志模型
class AlertLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    alert_id = db.Column(db.Integer, db.ForeignKey('alert.id'), nullable=False)
    operator = db.Column(db.String(50), nullable=False)  # 处理人
    action = db.Column(db.String(20), nullable=False)  # 操作类型：process, resolve, comment
    status = db.Column(db.String(20), nullable=False)  # 处理状态
    solution = db.Column(db.Text)  # 解决方案
    comment = db.Column(db.Text)  # 备注
    timestamp = db.Column(db.DateTime, default=datetime.now, nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "alert_id": self.alert_id,
            "operator": self.operator,
            "action": self.action,
            "status": self.status,
            "solution": self.solution,
            "comment": self.comment,
            "timestamp": self.timestamp.isoformat()
        }


# 数据模型定义
class ProductionData(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    line_id = db.Column(db.String(20), nullable=False)  # 产线ID
    plan_quantity = db.Column(db.Integer, nullable=False)
    actual_quantity = db.Column(db.Integer, nullable=False)
    yield_rate = db.Column(db.Float, nullable=False)
    timestamp = db.Column(db.DateTime, default=datetime.now, nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "line_id": self.line_id,
            "plan_quantity": self.plan_quantity,
            "actual_quantity": self.actual_quantity,
            "yield_rate": self.yield_rate,
            "timestamp": self.timestamp.isoformat()
        }


class EquipmentData(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    equip_id = db.Column(db.String(20), nullable=False)
    status = db.Column(db.String(20), nullable=False)
    temperature = db.Column(db.Float)
    pressure = db.Column(db.Float)
    oee = db.Column(db.Float)
    warning = db.Column(db.Boolean, default=False)
    warning_msg = db.Column(db.String(200))
    timestamp = db.Column(db.DateTime, default=datetime.now, nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "equip_id": self.equip_id,
            "status": self.status,
            "temperature": self.temperature,
            "pressure": self.pressure,
            "oee": self.oee,
            "warning": self.warning,
            "warning_msg": self.warning_msg,
            "timestamp": self.timestamp.isoformat()
        }


# 预警模型
class Alert(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    alert_type = db.Column(db.String(20), nullable=False)  # production, equipment, quality, etc.
    severity = db.Column(db.String(20), nullable=False)  # critical, warning
    message = db.Column(db.String(500), nullable=False)
    location = db.Column(db.String(100))  # 位置/产线/设备
    status = db.Column(db.String(20), default=AlertStatus.NEW.value)
    timestamp = db.Column(db.DateTime, default=datetime.now, nullable=False)
    processed_time = db.Column(db.DateTime)
    resolved_time = db.Column(db.DateTime)

    def to_dict(self):
        # 获取处理日志
        logs = AlertLog.query.filter_by(alert_id=self.id).order_by(AlertLog.timestamp.desc()).all()
        logs_data = [log.to_dict() for log in logs]
        
        return {
            "id": self.id,
            "alert_type": self.alert_type,
            "severity": self.severity,
            "message": self.message,
            "location": self.location,
            "status": self.status,
            "timestamp": self.timestamp.isoformat(),
            "processed_time": self.processed_time.isoformat() if self.processed_time else None,
            "resolved_time": self.resolved_time.isoformat() if self.resolved_time else None,
            "logs": logs_data
        }


class QualityData(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    line_id = db.Column(db.String(20), nullable=False)
    inspect_quantity = db.Column(db.Integer, nullable=False)
    pass_quantity = db.Column(db.Integer, nullable=False)
    defect_types = db.Column(db.String(500))  # JSON格式存储缺陷类型统计
    pass_rate = db.Column(db.Float, nullable=False)
    timestamp = db.Column(db.DateTime, default=datetime.now, nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "line_id": self.line_id,
            "inspect_quantity": self.inspect_quantity,
            "pass_quantity": self.pass_quantity,
            "defect_types": self.defect_types,
            "pass_rate": self.pass_rate,
            "timestamp": self.timestamp.isoformat()
        }


class QualityInspectionData(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    line_id = db.Column(db.String(20), nullable=False)
    inspection_type = db.Column(db.String(20), nullable=False)  # first, patrol, final
    inspect_quantity = db.Column(db.Integer, nullable=False)
    pass_quantity = db.Column(db.Integer, nullable=False)
    pass_rate = db.Column(db.Float, nullable=False)
    timestamp = db.Column(db.DateTime, default=datetime.now, nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "line_id": self.line_id,
            "inspection_type": self.inspection_type,
            "inspect_quantity": self.inspect_quantity,
            "pass_quantity": self.pass_quantity,
            "pass_rate": self.pass_rate,
            "timestamp": self.timestamp.isoformat()
        }

class MaterialData(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    material_id = db.Column(db.String(20), nullable=False)
    material_name = db.Column(db.String(100), nullable=False)
    stock_quantity = db.Column(db.Integer, nullable=False)
    safe_stock = db.Column(db.Integer, nullable=False)
    warning = db.Column(db.Boolean, default=False)
    timestamp = db.Column(db.DateTime, default=datetime.now, nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "material_id": self.material_id,
            "material_name": self.material_name,
            "stock_quantity": self.stock_quantity,
            "safe_stock": self.safe_stock,
            "warning": self.warning,
            "timestamp": self.timestamp.isoformat()
        }


class EnergyData(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    electricity = db.Column(db.Float, nullable=False)  # 电力消耗 kWh
    water = db.Column(db.Float, nullable=False)  # 水资源消耗 m³
    gas = db.Column(db.Float, nullable=False)  # 燃气消耗 m³
    total_cost = db.Column(db.Float, nullable=False)  # 总费用
    timestamp = db.Column(db.DateTime, default=datetime.now, nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "electricity": self.electricity,
            "water": self.water,
            "gas": self.gas,
            "total_cost": self.total_cost,
            "timestamp": self.timestamp.isoformat()
        }


class SafetyData(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    area = db.Column(db.String(50), nullable=False)  # 区域
    score = db.Column(db.Float, nullable=False)  # 安全评分 0-100
    warning = db.Column(db.Boolean, default=False)
    warning_msg = db.Column(db.String(200))
    timestamp = db.Column(db.DateTime, default=datetime.now, nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "area": self.area,
            "score": self.score,
            "warning": self.warning,
            "warning_msg": self.warning_msg,
            "timestamp": self.timestamp.isoformat()
        }


class PredictionData(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    equip_id = db.Column(db.String(20), nullable=False)
    param_type = db.Column(db.String(20), nullable=False)  # temperature, pressure
    forecast_values = db.Column(db.String(500), nullable=False)  # 预测值 JSON
    forecast_timestamps = db.Column(db.String(500), nullable=False)  # 时间戳 JSON
    normal_range_low = db.Column(db.Float, nullable=False)
    normal_range_high = db.Column(db.Float, nullable=False)
    anomaly_detected = db.Column(db.Boolean, default=False)
    anomaly_indices = db.Column(db.String(200))  # 异常索引 JSON
    timestamp = db.Column(db.DateTime, default=datetime.now, nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "equip_id": self.equip_id,
            "param_type": self.param_type,
            "forecast_values": json.loads(self.forecast_values),
            "forecast_timestamps": json.loads(self.forecast_timestamps),
            "normal_range_low": self.normal_range_low,
            "normal_range_high": self.normal_range_high,
            "anomaly_detected": self.anomaly_detected,
            "anomaly_indices": json.loads(self.anomaly_indices) if self.anomaly_indices else [],
            "timestamp": self.timestamp.isoformat()
        }


# 企业微信推送功能实现
class WeChatNotification:
    def __init__(self):
        self.access_token = None
        self.token_expiry = 0  # 令牌过期时间戳

    def get_access_token(self):
        """获取企业微信访问令牌"""
        # 检查令牌是否有效
        current_time = time.time()
        if self.access_token and current_time < self.token_expiry:
            return self.access_token

        # 重新获取令牌
        url = f"https://qyapi.weixin.qq.com/cgi-bin/gettoken?corpid={WECHAT_CONFIG['corpid']}&corpsecret={WECHAT_CONFIG['secret']}"

        try:
            response = requests.get(url, timeout=10)
            result = response.json()

            if result.get("errcode") == 0:
                self.access_token = result.get("access_token")
                self.token_expiry = current_time + WECHAT_CONFIG["token_expires_in"] - 300  # 提前5分钟过期
                return self.access_token
            else:
                app.logger.error(f"获取企业微信令牌失败: {result.get('errmsg')}")
                return None
        except Exception as e:
            app.logger.error(f"获取企业微信令牌异常: {str(e)}")
            return None

    def send_text_message(self, content, tousers=None):
        """发送文本消息到企业微信"""
        # 检查是否配置了企业微信信息
        if not WECHAT_CONFIG["corpid"] or not WECHAT_CONFIG["secret"] or WECHAT_CONFIG["agentid"] == 0:
            app.logger.warning("企业微信未配置，不发送消息")
            return False

        # 获取接收人列表
        tousers = tousers or WECHAT_CONFIG["tousers"]
        if not tousers:
            app.logger.warning("没有指定接收人，不发送企业微信消息")
            return False

        # 获取访问令牌
        access_token = self.get_access_token()
        if not access_token:
            return False

        # 构建消息内容
        url = f"https://qyapi.weixin.qq.com/cgi-bin/message/send?access_token={access_token}"
        data = {
            "touser": "|".join(tousers),
            "msgtype": "text",
            "agentid": WECHAT_CONFIG["agentid"],
            "text": {
                "content": content
            },
            "safe": 0
        }

        try:
            response = requests.post(url, json=data, timeout=10)
            result = response.json()

            if result.get("errcode") == 0:
                app.logger.info(f"企业微信消息发送成功")
                return True
            else:
                app.logger.error(f"企业微信消息发送失败: {result.get('errmsg')}")
                return False
        except Exception as e:
            app.logger.error(f"企业微信消息发送异常: {str(e)}")
            return False


# 初始化企业微信通知实例
wechat_notifier = WeChatNotification()


# 发送预警通知的函数
def send_alert_notification(alert_id):
    """通过预警ID发送通知，避免直接传递对象导致的数据库问题"""
    try:
        # 使用应用上下文获取最新的预警信息
        with app.app_context():
            # 通过ID重新查询，确保获取的是完整有效的对象
            alert = db.session.get(Alert, alert_id)
            if not alert:
                app.logger.error(f"无法找到ID为{alert_id}的预警记录")
                return

            # 检查必要属性
            if not alert.timestamp:
                app.logger.error(f"预警ID {alert_id} 缺少时间戳")
                return

            if not alert.alert_type or not alert.severity or not alert.message:
                app.logger.error(f"预警ID {alert_id} 信息不完整")
                return

            # 格式化消息内容
            time_str = alert.timestamp.strftime("%Y-%m-%d %H:%M:%S")
            content = f"""【紧急生产预警】
类型：{alert.alert_type}
级别：{alert.severity}
位置：{alert.location or '未知'}
时间：{time_str}
详情：{alert.message}

请及时处理！"""

            # 发送企业微信消息
            wechat_notifier.send_text_message(content)

    except Exception as e:
        app.logger.error(f"发送预警通知失败: {str(e)}")


# API路由
@app.route('/')
def index():
    return render_template('index.html')


# 获取产线列表
@app.route('/api/production_lines')
def get_production_lines():
    return jsonify(PRODUCTION_LINES)


# 获取生产数据（支持按产线筛选）
@app.route('/api/production')
def get_production_data():
    line_id = request.args.get('line_id', '')

    # 查询最近24小时的数据
    twenty_four_hours_ago = datetime.now() - timedelta(hours=24)

    if line_id and line_id in PRODUCTION_LINES:
        # 只查询指定产线的数据
        data = ProductionData.query.filter(
            ProductionData.line_id == line_id,
            ProductionData.timestamp >= twenty_four_hours_ago
        ).order_by(ProductionData.timestamp).all()
    else:
        # 查询所有产线的数据
        data = ProductionData.query.filter(
            ProductionData.timestamp >= twenty_four_hours_ago
        ).order_by(ProductionData.timestamp).all()

    return jsonify([item.to_dict() for item in data])


@app.route('/api/equipment')
def get_equipment_data():
    # 只返回最新的设备数据
    latest_data = []
    for equip_id in EQUIPMENT_IDS:
        latest = EquipmentData.query.filter_by(equip_id=equip_id).order_by(EquipmentData.timestamp.desc()).first()
        if latest:
            latest_data.append(latest.to_dict())
    return jsonify(latest_data)


@app.route('/api/equipment_list')
def get_equipment_list():
    return jsonify(EQUIPMENT_IDS)


@app.route('/api/quality')
def get_quality_data():
    # 兼容旧接口：返回最近的综合质量数据（保留）
    result = {}
    for line_id in PRODUCTION_LINES:
        latest = QualityData.query.filter_by(line_id=line_id).order_by(QualityData.timestamp.desc()).first()
        if latest:
            result[line_id] = latest.to_dict()
    return jsonify(result)


@app.route('/api/quality_inspections')
def get_quality_inspections():
    """按产线和检验类型返回最新的质量检验数据（首件/巡检/终检）"""
    result = {}
    inspection_types = ['first', 'patrol', 'final']
    for line_id in PRODUCTION_LINES:
        result[line_id] = {}
        for itype in inspection_types:
            latest = QualityInspectionData.query.filter_by(
                line_id=line_id, inspection_type=itype
            ).order_by(QualityInspectionData.timestamp.desc()).first()
            if latest:
                result[line_id][itype] = latest.to_dict()
    return jsonify(result)


@app.route('/api/quality_inspections/timeseries')
def get_quality_inspections_timeseries():
    """获取指定产线在时间范围内的首件/巡检/终检合格率时间序列"""
    line_id = request.args.get('line_id', '')
    time_filter = request.args.get('time', '7days')

    if not line_id or line_id not in PRODUCTION_LINES:
        return jsonify({"error": "缺少或非法的产线参数"}), 400

    now = datetime.now()
    if time_filter == 'today':
        start_time = now.replace(hour=0, minute=0, second=0, microsecond=0)
    elif time_filter == 'yesterday':
        y = now - timedelta(days=1)
        start_time = y.replace(hour=0, minute=0, second=0, microsecond=0)
    elif time_filter in ('week', '7days'):
        start_time = now - timedelta(days=7)
    elif time_filter == '30days':
        start_time = now - timedelta(days=30)
    else:
        start_time = now - timedelta(days=7)

    # 查询时间范围内的数据
    records = QualityInspectionData.query.filter(
        QualityInspectionData.line_id == line_id,
        QualityInspectionData.timestamp >= start_time
    ).order_by(QualityInspectionData.timestamp.asc()).all()

    # 以分钟为粒度聚合，并对三类检验进行对齐
    buckets = {}
    for rec in records:
        key = rec.timestamp.strftime('%Y-%m-%d %H:%M')
        if key not in buckets:
            buckets[key] = {"first": None, "patrol": None, "final": None}
        if rec.inspection_type in buckets[key]:
            buckets[key][rec.inspection_type] = rec.pass_rate

    labels = sorted(buckets.keys())
    first = []
    patrol = []
    final = []
    for ts in labels:
        d = buckets[ts]
        first.append(round(d["first"] * 100, 1) if d["first"] is not None else None)
        patrol.append(round(d["patrol"] * 100, 1) if d["patrol"] is not None else None)
        final.append(round(d["final"] * 100, 1) if d["final"] is not None else None)

    return jsonify({
        "line_id": line_id,
        "labels": labels,
        "first_rates": first,
        "patrol_rates": patrol,
        "final_rates": final
    })


@app.route('/api/materials')
def get_materials_data():
    # 返回所有物料的最新数据
    materials = MaterialData.query.group_by(MaterialData.material_id).having(
        MaterialData.timestamp == db.func.max(MaterialData.timestamp)
    ).all()
    return jsonify([item.to_dict() for item in materials])


@app.route('/api/energy')
def get_energy_data():
    # 获取今日和昨日的能耗数据
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    yesterday = today - timedelta(days=1)

    today_data = EnergyData.query.filter(EnergyData.timestamp >= today).all()
    yesterday_data = EnergyData.query.filter(
        EnergyData.timestamp >= yesterday,
        EnergyData.timestamp < today
    ).all()

    return jsonify({
        "today": [item.to_dict() for item in today_data],
        "yesterday": [item.to_dict() for item in yesterday_data]
    })


@app.route('/api/safety')
def get_safety_data():
    # 获取所有区域的最新安全数据
    safety_areas = db.session.query(
        SafetyData.area,
        db.func.max(SafetyData.timestamp).label('max_time')
    ).group_by(SafetyData.area).all()

    result = {}
    for area, max_time in safety_areas:
        latest = SafetyData.query.filter_by(area=area, timestamp=max_time).first()
        if latest:
            result[area] = latest.to_dict()

    return jsonify(result)


@app.route('/api/predictions/<equip_id>')
def get_predictions(equip_id):
    # 获取设备的温度和压力预测数据
    temp_pred = PredictionData.query.filter_by(
        equip_id=equip_id,
        param_type='temperature'
    ).order_by(PredictionData.timestamp.desc()).first()

    pressure_pred = PredictionData.query.filter_by(
        equip_id=equip_id,
        param_type='pressure'
    ).order_by(PredictionData.timestamp.desc()).first()

    result = {}
    if temp_pred:
        result['temperature'] = temp_pred.to_dict()
    if pressure_pred:
        result['pressure'] = pressure_pred.to_dict()

    return jsonify(result)


@app.route('/api/predictions/<equip_id>/model-info')
def get_model_info(equip_id):
    """获取ARIMA模型信息"""
    try:
        from predictive_maintenance import ARIMAPredictiveMaintenance
        
        # 创建预测维护实例
        model_dir = os.path.join(os.path.dirname(__file__), 'models')
        predictor = ARIMAPredictiveMaintenance(
            model_dir=model_dir,
            db_session=db.session,
            logger=app.logger,
            forecast_steps=10
        )
        
        # 获取温度和压力模型信息
        temp_info = predictor.get_model_performance(equip_id, 'temperature')
        pressure_info = predictor.get_model_performance(equip_id, 'pressure')
        
        result = {
            'equip_id': equip_id,
            'temperature_model': temp_info,
            'pressure_model': pressure_info
        }
        
        return jsonify(result)
        
    except Exception as e:
        app.logger.error(f"获取模型信息失败: {str(e)}")
        return jsonify({'error': '获取模型信息失败'}), 500


@app.route('/api/predictions/<equip_id>/retrain', methods=['POST'])
def retrain_model(equip_id):
    """重新训练ARIMA模型"""
    try:
        from predictive_maintenance import ARIMAPredictiveMaintenance
        
        # 创建预测维护实例
        model_dir = os.path.join(os.path.dirname(__file__), 'models')
        predictor = ARIMAPredictiveMaintenance(
            model_dir=model_dir,
            db_session=db.session,
            logger=app.logger,
            forecast_steps=10
        )
        
        # 重新训练温度和压力模型
        temp_success = predictor._train_arima_model(
            equip_id, 
            'temperature', 
            predictor._generate_synthetic_data(equip_id, 'temperature')
        )
        pressure_success = predictor._train_arima_model(
            equip_id, 
            'pressure', 
            predictor._generate_synthetic_data(equip_id, 'pressure')
        )
        
        result = {
            'equip_id': equip_id,
            'temperature_retrained': temp_success is not None,
            'pressure_retrained': pressure_success is not None
        }
        
        return jsonify(result)
        
    except Exception as e:
        app.logger.error(f"重新训练模型失败: {str(e)}")
        return jsonify({'error': '重新训练模型失败'}), 500


# 预警相关API
@app.route('/api/alerts')
def get_alerts():
    alert_type = request.args.get('type', '')
    severity = request.args.get('severity', '')
    time_filter = request.args.get('time', 'today')
    status = request.args.get('status', '')
    hide_resolved = request.args.get('hide_resolved', 'false').lower() in ('1', 'true', 'yes')
    # 分页参数
    try:
        page = int(request.args.get('page', 1))
    except Exception:
        page = 1
    try:
        page_size = int(request.args.get('page_size', 20))
    except Exception:
        page_size = 20
    page = max(1, page)
    # 限制每页最大数量，避免过大请求
    page_size = max(1, min(page_size, 100))

    # 时间筛选
    now = datetime.now()
    if time_filter == 'today':
        time_condition = Alert.timestamp >= now.replace(hour=0, minute=0, second=0, microsecond=0)
    elif time_filter == 'yesterday':
        yesterday = now - timedelta(days=1)
        time_condition = db.and_(
            Alert.timestamp >= yesterday.replace(hour=0, minute=0, second=0, microsecond=0),
            Alert.timestamp < now.replace(hour=0, minute=0, second=0, microsecond=0)
        )
    elif time_filter == 'week' or time_filter == '7days':
        week_ago = now - timedelta(days=7)
        time_condition = Alert.timestamp >= week_ago
    elif time_filter == '30days':
        month_ago = now - timedelta(days=30)
        time_condition = Alert.timestamp >= month_ago
    else:
        time_condition = Alert.timestamp <= now  # 所有时间

    # 构建查询条件
    query = Alert.query.filter(time_condition)

    if alert_type:
        query = query.filter(Alert.alert_type == alert_type)
    if severity:
        query = query.filter(Alert.severity == severity)
    if status:
        query = query.filter(Alert.status == status)
    if hide_resolved:
        query = query.filter(Alert.status != AlertStatus.RESOLVED.value)

    # 统计总数用于分页
    total = query.count()
    # 统计活动预警及分级别数量（基于相同筛选条件）
    active_count = query.filter(Alert.status != AlertStatus.RESOLVED.value).count()
    critical_count = query.filter(
        Alert.status != AlertStatus.RESOLVED.value,
        Alert.severity == 'critical'
    ).count()
    warning_count = query.filter(
        Alert.status != AlertStatus.RESOLVED.value,
        Alert.severity == 'warning'
    ).count()
    # 按时间倒序并分页
    alerts = query.order_by(Alert.timestamp.desc()).offset((page - 1) * page_size).limit(page_size).all()
    return jsonify({
        "items": [item.to_dict() for item in alerts],
        "total": total,
        "page": page,
        "page_size": page_size,
        "total_pages": (total + page_size - 1) // page_size,
        "active_total": active_count,
        "critical_total": critical_count,
        "warning_total": warning_count
    })


@app.route('/api/alerts/<int:alert_id>/resolve', methods=['POST'])
def resolve_alert(alert_id):
    data = request.get_json() or {}
    operator = data.get('operator', '系统管理员')
    solution = data.get('solution', '')
    comment = data.get('comment', '')
    
    alert = Alert.query.get_or_404(alert_id)
    alert.status = AlertStatus.RESOLVED.value
    alert.resolved_time = datetime.now()
    
    # 记录处理日志
    log = AlertLog(
        alert_id=alert_id,
        operator=operator,
        action='resolve',
        status=AlertStatus.RESOLVED.value,
        solution=solution,
        comment=comment
    )
    db.session.add(log)
    db.session.commit()
    return jsonify({"status": "success"})


@app.route('/api/alerts/<int:alert_id>/process', methods=['POST'])
def process_alert(alert_id):
    data = request.get_json() or {}
    operator = data.get('operator', '系统管理员')
    comment = data.get('comment', '')
    
    alert = Alert.query.get_or_404(alert_id)
    alert.status = AlertStatus.PROCESSING.value
    alert.processed_time = datetime.now()
    
    # 记录处理日志
    log = AlertLog(
        alert_id=alert_id,
        operator=operator,
        action='process',
        status=AlertStatus.PROCESSING.value,
        comment=comment
    )
    db.session.add(log)
    db.session.commit()
    return jsonify({"status": "success"})


@app.route('/api/alerts/<int:alert_id>/logs', methods=['GET'])
def get_alert_logs(alert_id):
    """获取预警处理日志"""
    logs = AlertLog.query.filter_by(alert_id=alert_id).order_by(AlertLog.timestamp.desc()).all()
    return jsonify([log.to_dict() for log in logs])


@app.route('/api/alerts/<int:alert_id>/logs', methods=['POST'])
def add_alert_log(alert_id):
    """添加预警处理日志"""
    data = request.get_json()
    if not data:
        return jsonify({"error": "缺少必要参数"}), 400
    
    operator = data.get('operator', '系统管理员')
    action = data.get('action', 'comment')
    status = data.get('status', '')
    solution = data.get('solution', '')
    comment = data.get('comment', '')
    
    log = AlertLog(
        alert_id=alert_id,
        operator=operator,
        action=action,
        status=status,
        solution=solution,
        comment=comment
    )
    db.session.add(log)
    db.session.commit()
    return jsonify({"status": "success", "log": log.to_dict()})


@app.route('/api/alerts/<int:alert_id>', methods=['GET'])
def get_alert_by_id(alert_id):
    """获取单条预警详情"""
    alert = Alert.query.get_or_404(alert_id)
    return jsonify(alert.to_dict())


# 数据生成函数
def generate_production_data():
    with app.app_context():
        for line_id in PRODUCTION_LINES:
            plan_quantity = random.randint(800, 1200)
            actual_quantity = random.randint(int(plan_quantity * 0.7), plan_quantity)
            yield_rate = round(random.uniform(0.85, 0.99), 4)

            production = ProductionData(
                line_id=line_id,
                plan_quantity=plan_quantity,
                actual_quantity=actual_quantity,
                yield_rate=yield_rate
            )

            db.session.add(production)

            # 随机生成生产预警
            if random.random() < 0.15:
                if actual_quantity / plan_quantity < 0.8:
                    alert = Alert(
                        alert_type="production",
                        severity="critical" if random.random() < 0.3 else "warning",
                        message=f"生产计划达成率低: {round(actual_quantity / plan_quantity * 100, 1)}%",
                        location=line_id
                    )
                    db.session.add(alert)
                    db.session.flush()  # 立即写入以获取ID

                    # 如果是紧急预警，发送企业微信通知
                    if alert.severity == "critical":
                        threading.Thread(target=send_alert_notification, args=(alert.id,)).start()

        db.session.commit()


def generate_equipment_data():
    with app.app_context():
        statuses = ["running", "stopped", "maintenance"]

        for equip_id in EQUIPMENT_IDS:
            status = random.choices(
                statuses,
                weights=[0.7, 0.1, 0.2]  # 运行中概率最高
            )[0]

            temperature = None
            pressure = None
            oee = None
            warning = False
            warning_msg = ""
            alert = None

            if status == "running":
                # 运行中设备才有温度、压力和OEE数据
                base_temp = 50 if "EQP-001" in equip_id else 30
                temperature = round(random.uniform(base_temp - 5, base_temp + 15), 1)

                base_pressure = 1000 if "EQP-002" in equip_id else 500
                pressure = round(random.uniform(base_pressure - 50, base_pressure + 200), 1)

                oee = round(random.uniform(60, 98), 1)

                # 设备异常检测
                if temperature > (base_temp + 10) or pressure > (base_pressure + 150):
                    warning = True
                    warning_msg = f"温度过高: {temperature}°C" if temperature > (
                                base_temp + 10) else f"压力过高: {pressure}Pa"

                    # 添加设备预警
                    alert = Alert(
                        alert_type="equipment",
                        severity="critical" if (
                                    temperature > base_temp + 12 or pressure > base_pressure + 180) else "warning",
                        message=warning_msg,
                        location=equip_id
                    )
                    db.session.add(alert)
                    db.session.flush()  # 立即写入以获取ID

            equipment = EquipmentData(
                equip_id=equip_id,
                status=status,
                temperature=temperature,
                pressure=pressure,
                oee=oee,
                warning=warning,
                warning_msg=warning_msg
            )

            db.session.add(equipment)

            # 生成设备预测数据
            generate_prediction_data(equip_id)

            # 只有当alert有效且是紧急级别时才发送通知
            if alert is not None and alert.severity == "critical" and alert.id is not None:
                threading.Thread(target=send_alert_notification, args=(alert.id,)).start()

        db.session.commit()


def generate_prediction_data(equip_id):
    """使用ARIMA模型生成设备预测数据"""
    with app.app_context():
        try:
            # 导入ARIMA预测模块
            from predictive_maintenance import ARIMAPredictiveMaintenance
            
            # 创建预测维护实例
            model_dir = os.path.join(os.path.dirname(__file__), 'models')
            predictor = ARIMAPredictiveMaintenance(
                model_dir=model_dir,
                db_session=db.session,
                logger=app.logger,
                forecast_steps=10
            )
            
            # 为设备生成预测数据
            success = predictor.generate_equipment_forecast_data(equip_id)
            
            if success:
                app.logger.info(f"成功为设备 {equip_id} 生成ARIMA预测数据")
            else:
                app.logger.warning(f"为设备 {equip_id} 生成ARIMA预测数据失败，使用简单预测")
                # 降级到简单预测
                _generate_simple_prediction(equip_id)
                
        except Exception as e:
            app.logger.error(f"ARIMA预测失败，使用简单预测: {str(e)}")
            # 降级到简单预测
            _generate_simple_prediction(equip_id)


def _generate_simple_prediction(equip_id):
    """简单预测作为降级方案"""
    # 生成未来10个时间点的预测数据
    forecast_count = 10
    timestamps = [(datetime.now() + timedelta(minutes=i * 10)).isoformat() for i in range(forecast_count)]

    # 温度预测
    base_temp = 50 if "EQP-001" in equip_id else 30
    temp_values = [round(base_temp + random.uniform(-2, 3) + (i * 0.5 if random.random() < 0.3 else 0), 1) for i in
                   range(forecast_count)]
    temp_normal_low = base_temp - 5
    temp_normal_high = base_temp + 10
    temp_anomalies = [i for i, val in enumerate(temp_values) if val > temp_normal_high or val < temp_normal_low]

    # 压力预测
    base_pressure = 1000 if "EQP-002" in equip_id else 500
    pressure_values = [round(base_pressure + random.uniform(-30, 50) + (i * 5 if random.random() < 0.25 else 0), 1)
                       for i in range(forecast_count)]
    pressure_normal_low = base_pressure - 50
    pressure_normal_high = base_pressure + 150
    pressure_anomalies = [i for i, val in enumerate(pressure_values) if
                          val > pressure_normal_high or val < pressure_normal_low]

    # 保存温度预测
    temp_pred = PredictionData(
        equip_id=equip_id,
        param_type="temperature",
        forecast_values=json.dumps(temp_values),
        forecast_timestamps=json.dumps(timestamps),
        normal_range_low=temp_normal_low,
        normal_range_high=temp_normal_high,
        anomaly_detected=len(temp_anomalies) > 0,
        anomaly_indices=json.dumps(temp_anomalies) if temp_anomalies else None
    )

    # 保存压力预测
    pressure_pred = PredictionData(
        equip_id=equip_id,
        param_type="pressure",
        forecast_values=json.dumps(pressure_values),
        forecast_timestamps=json.dumps(timestamps),
        normal_range_low=pressure_normal_low,
        normal_range_high=pressure_normal_high,
        anomaly_detected=len(pressure_anomalies) > 0,
        anomaly_indices=json.dumps(pressure_anomalies) if pressure_anomalies else None
    )

    db.session.add(temp_pred)
    db.session.add(pressure_pred)

    # 如果预测到异常，创建预警
    if len(temp_anomalies) > 0:
        alert = Alert(
            alert_type="equipment",
            severity="critical" if any(val > temp_normal_high + 2 for val in temp_values) else "warning",
            message=f"预测到温度异常，将超出正常范围",
            location=equip_id
        )
        db.session.add(alert)
        db.session.flush()  # 立即写入以获取ID

        # 如果是紧急预警，发送企业微信通知
        if alert.severity == "critical" and alert.id is not None:
            threading.Thread(target=send_alert_notification, args=(alert.id,)).start()

    if len(pressure_anomalies) > 0:
        alert = Alert(
            alert_type="equipment",
            severity="critical" if any(val > pressure_normal_high + 20 for val in pressure_values) else "warning",
            message=f"预测到压力异常，将超出正常范围",
            location=equip_id
        )
        db.session.add(alert)
        db.session.flush()  # 立即写入以获取ID

        # 如果是紧急预警，发送企业微信通知
        if alert.severity == "critical" and alert.id is not None:
            threading.Thread(target=send_alert_notification, args=(alert.id,)).start()


def generate_quality_data():
    with app.app_context():
        for line_id in PRODUCTION_LINES:
            inspect_quantity = random.randint(500, 1000)
            pass_rate = round(random.uniform(0.85, 0.99), 4)
            pass_quantity = int(inspect_quantity * pass_rate)

            # 生成缺陷类型统计
            defect_types = {
                "外观": random.randint(0, max(1, inspect_quantity - pass_quantity // 3)),
                "尺寸": random.randint(0, max(1, inspect_quantity - pass_quantity // 3)),
                "性能": random.randint(0, max(1, inspect_quantity - pass_quantity // 3))
            }

            quality = QualityData(
                line_id=line_id,
                inspect_quantity=inspect_quantity,
                pass_quantity=pass_quantity,
                defect_types=json.dumps(defect_types),
                pass_rate=pass_rate
            )

            db.session.add(quality)

            # 质量预警
            if pass_rate < 0.9:
                alert = Alert(
                    alert_type="quality",
                    severity="critical" if pass_rate < 0.85 else "warning",
                    message=f"产品合格率低: {round(pass_rate * 100, 1)}%",
                    location=line_id
                )
                db.session.add(alert)
                db.session.flush()  # 立即写入以获取ID

                # 如果是紧急预警，发送企业微信通知
                if alert.severity == "critical" and alert.id is not None:
                    threading.Thread(target=send_alert_notification, args=(alert.id,)).start()

        db.session.commit()


def generate_quality_inspection_data():
    """生成首件检验、巡检、终检的质量数据"""
    with app.app_context():
        for line_id in PRODUCTION_LINES:
            # 配置不同检验类型的样本量与良率分布
            configs = {
                'first': {
                    'inspect_min': 20, 'inspect_max': 50,
                    'pass_min': 0.90, 'pass_max': 0.99
                },
                'patrol': {
                    'inspect_min': 30, 'inspect_max': 80,
                    'pass_min': 0.92, 'pass_max': 0.99
                },
                'final': {
                    'inspect_min': 300, 'inspect_max': 700,
                    'pass_min': 0.85, 'pass_max': 0.98
                }
            }

            for itype, cfg in configs.items():
                inspect_quantity = random.randint(cfg['inspect_min'], cfg['inspect_max'])
                pass_rate = round(random.uniform(cfg['pass_min'], cfg['pass_max']), 4)
                pass_quantity = int(inspect_quantity * pass_rate)

                record = QualityInspectionData(
                    line_id=line_id,
                    inspection_type=itype,
                    inspect_quantity=inspect_quantity,
                    pass_quantity=pass_quantity,
                    pass_rate=pass_rate
                )
                db.session.add(record)

                # 质量预警：根据不同类型阈值发出预警
                threshold = 0.9 if itype != 'final' else 0.88
                if pass_rate < threshold:
                    readable = {'first': '首件检验', 'patrol': '巡检', 'final': '终检'}
                    alert = Alert(
                        alert_type="quality",
                        severity="critical" if pass_rate < threshold - 0.05 else "warning",
                        message=f"{readable.get(itype, itype)}合格率低: {round(pass_rate * 100, 1)}%",
                        location=line_id
                    )
                    db.session.add(alert)
                    db.session.flush()
                    if alert.severity == "critical" and alert.id is not None:
                        threading.Thread(target=send_alert_notification, args=(alert.id,)).start()

        db.session.commit()


def generate_material_data():
    materials = [
        {"id": "MAT-001", "name": "原材料A", "safe": 500},
        {"id": "MAT-002", "name": "原材料B", "safe": 300},
        {"id": "MAT-003", "name": "零部件C", "safe": 200},
        {"id": "MAT-004", "name": "包装材料", "safe": 1000}
    ]

    with app.app_context():
        for mat in materials:
            # 随机生成库存，有15%概率低于安全库存
            if random.random() < 0.15:
                stock = random.randint(0, int(mat["safe"] * 0.8))
                warning = True
            else:
                stock = random.randint(mat["safe"], int(mat["safe"] * 2))
                warning = False

            material = MaterialData(
                material_id=mat["id"],
                material_name=mat["name"],
                stock_quantity=stock,
                safe_stock=mat["safe"],
                warning=warning
            )

            db.session.add(material)

            # 物料预警
            if warning:
                alert = Alert(
                    alert_type="material",
                    severity="critical" if stock < mat["safe"] * 0.3 else "warning",
                    message=f"{mat['name']}库存不足: 当前{stock}，安全库存{mat['safe']}",
                    location="仓库"
                )
                db.session.add(alert)
                db.session.flush()  # 立即写入以获取ID

                # 如果是紧急预警，发送企业微信通知
                if alert.severity == "critical" and alert.id is not None:
                    threading.Thread(target=send_alert_notification, args=(alert.id,)).start()

        db.session.commit()


def generate_energy_data():
    with app.app_context():
        # 生成每小时能耗数据
        electricity = round(random.uniform(50, 150), 2)
        water = round(random.uniform(5, 20), 2)
        gas = round(random.uniform(10, 30), 2)

        # 计算费用 (假设：电1.2元/kWh，水5元/m³，气8元/m³)
        total_cost = round(electricity * 1.2 + water * 5 + gas * 8, 2)

        energy = EnergyData(
            electricity=electricity,
            water=water,
            gas=gas,
            total_cost=total_cost
        )

        db.session.add(energy)

        # 能耗预警
        if electricity > 130 or total_cost > 300:
            alert = Alert(
                alert_type="energy",
                severity="critical" if (electricity > 140 or total_cost > 350) else "warning",
                message=f"能耗过高: 电力{electricity}kWh，总费用{total_cost}元",
                location="全厂"
            )
            db.session.add(alert)
            db.session.flush()  # 立即写入以获取ID

            # 如果是紧急预警，发送企业微信通知
            if alert.severity == "critical" and alert.id is not None:
                threading.Thread(target=send_alert_notification, args=(alert.id,)).start()

        db.session.commit()


def generate_safety_data():
    areas = ["车间A", "车间B", "仓库", "办公区", "配电房"]

    with app.app_context():
        for area in areas:
            # 安全评分 70-100
            score = round(random.uniform(70, 100), 1)
            warning = score < 85
            warning_msg = ""

            if warning:
                issues = [
                    "消防器材过期",
                    "安全通道堵塞",
                    "设备防护缺失",
                    "员工未按规定佩戴防护用品",
                    "应急灯故障"
                ]
                warning_msg = random.choice(issues)

            safety = SafetyData(
                area=area,
                score=score,
                warning=warning,
                warning_msg=warning_msg
            )

            db.session.add(safety)

            # 安全预警
            if warning:
                alert = Alert(
                    alert_type="safety",
                    severity="critical" if score < 75 else "warning",
                    message=f"安全评分低({score}): {warning_msg}",
                    location=area
                )
                db.session.add(alert)
                db.session.flush()  # 立即写入以获取ID

                # 如果是紧急预警，发送企业微信通知
                if alert.severity == "critical" and alert.id is not None:
                    threading.Thread(target=send_alert_notification, args=(alert.id,)).start()

        db.session.commit()


def run_scheduler():
    # 每60秒生成一次新数据
    while True:
        try:
            generate_production_data()
            generate_equipment_data()
            generate_quality_data()
            generate_quality_inspection_data()
            generate_material_data()
            generate_energy_data()
            generate_safety_data()
        except Exception as e:
            app.logger.error(f"数据生成调度器错误: {str(e)}")
        time.sleep(60)


# 创建数据库表和初始化数据
def init_database():
    with app.app_context():
        db.create_all()
        # 生成初始数据
        generate_production_data()
        generate_equipment_data()
        generate_quality_data()
        generate_quality_inspection_data()
        generate_material_data()
        generate_energy_data()
        generate_safety_data()
        app.logger.info("数据库初始化完成")


if __name__ == '__main__':
    # 初始化数据库
    init_database()

    # 启动数据生成线程
    scheduler_thread = threading.Thread(target=run_scheduler, daemon=True)
    scheduler_thread.start()

    # 启动应用，允许局域网访问
    app.run(host='0.0.0.0', port=5000, debug=False)

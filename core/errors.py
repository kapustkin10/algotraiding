class AppError(Exception):
    pass
class MarketDataError(AppError): pass
class AIError(AppError): pass
class RiskError(AppError): pass
class TradingError(AppError): pass

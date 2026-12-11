//+------------------------------------------------------------------+
//|                                          DeltaForgeBridge.mqh    |
//|        HTTP bridge between a MetaTrader EA and the DeltaForge API |
//+------------------------------------------------------------------+
//| One source for MetaTrader 4 and MetaTrader 5: the platform       |
//| specific calls sit inside  #ifdef __MQL5__ ... #else ... #endif  |
//| blocks, everything else (JSON, HTTP, protocol) is shared. The     |
//| copy in mql4/Include must stay identical to this file; a test in  |
//| the repository enforces that.                                     |
//|                                                                  |
//| Protocol: see docs/architecture.md and code/backend/bridge/.      |
//|   POST /api/ea/register   handshake, returns server settings      |
//|   POST /api/ea/heartbeat  account + positions, returns settings   |
//|   POST /api/ea/signal     closed bars in, trade decision out      |
//|   POST /api/ea/trades     closed trades in (online learning)      |
//| Every request carries the X-DeltaForge-EA-Key header.             |
//|                                                                  |
//| The URL must be allowed in:                                       |
//|   Tools > Options > Expert Advisors > Allow WebRequest for URL    |
//+------------------------------------------------------------------+
#ifndef DELTAFORGE_BRIDGE_MQH
#define DELTAFORGE_BRIDGE_MQH

#define DF_BRIDGE_VERSION "1.0"

//--- decision returned by /api/ea/signal
struct SDfDecision
  {
   bool     ok;                // request succeeded and the reply parsed
   int      direction;         // 1 = buy, -1 = sell, 0 = no trade
   string   reason;            // "ok" or why no trade was taken
   string   decision_id;       // 8 hex chars, carried in the order comment
   double   confluence;
   double   ml_score;
   double   probability;
   int      votes_buy;
   int      votes_sell;
   int      total;
   string   hits;
   double   entry;
   double   sl;
   double   tp;
   double   lots;
  };

//--- settings the server pushes with every reply
struct SDfServerConfig
  {
   bool     valid;             // at least one reply has been parsed
   bool     trading_enabled;   // false while paused from the API/dashboard
   bool     anomaly;           // server-side anomaly detector has fired
   string   anomaly_reason;
   bool     trail_enabled;
   int      trail_type;        // 0 ATR, 1 percent, 2 dollar, 3 time, 4 volatility
   double   trail_atr_mult;
   int      trail_atr_period;
   double   trail_percent;
   double   trail_dollar;
   int      trail_time_mins;
   double   trail_volatility_mult;
  };

//+------------------------------------------------------------------+
//| Minimal JSON reader for the server's flat replies                 |
//+------------------------------------------------------------------+
//--- index of the value that follows  "key":  or -1
int DF_FindValue(const string json, const string key)
  {
   string needle = "\"" + key + "\"";
   int n = StringLen(json);
   int from = 0;
   while(from < n)
     {
      int p = StringFind(json, needle, from);
      if(p < 0)
         return(-1);
      int q = p + StringLen(needle);
      while(q < n && StringGetCharacter(json, q) == ' ')
         q++;
      if(q < n && StringGetCharacter(json, q) == ':')
        {
         q++;
         while(q < n && StringGetCharacter(json, q) == ' ')
            q++;
         if(q < n)
            return(q);
         return(-1);
        }
      from = p + 1;
     }
   return(-1);
  }

double DF_GetNum(const string json, const string key, const double def = 0.0)
  {
   int p = DF_FindValue(json, key);
   if(p < 0)
      return(def);
   int n = StringLen(json);
   int e = p;
   int expAt = -1;
   while(e < n)
     {
      ushort c = StringGetCharacter(json, e);
      if(c == 'e' || c == 'E')
        {
         if(expAt < 0)
            expAt = e;
         e++;
        }
      else
         if((c >= '0' && c <= '9') || c == '-' || c == '+' || c == '.')
            e++;
         else
            break;
     }
   if(e == p)
      return(def);
   if(expAt < 0)
      return(StringToDouble(StringSubstr(json, p, e - p)));
//--- scientific notation, e.g. 1e-05
   double mant = StringToDouble(StringSubstr(json, p, expAt - p));
   int ex = (int)StringToInteger(StringSubstr(json, expAt + 1, e - expAt - 1));
   return(mant * MathPow(10.0, ex));
  }

bool DF_GetBool(const string json, const string key, const bool def = false)
  {
   int p = DF_FindValue(json, key);
   if(p < 0)
      return(def);
   if(StringSubstr(json, p, 4) == "true")
      return(true);
   if(StringSubstr(json, p, 5) == "false")
      return(false);
   return(def);
  }

string DF_GetStr(const string json, const string key, const string def = "")
  {
   int p = DF_FindValue(json, key);
   if(p < 0 || StringGetCharacter(json, p) != '"')
      return(def);
   p++;
   int e = StringFind(json, "\"", p);
   if(e < 0)
      return(def);
   return(StringSubstr(json, p, e - p));
  }

//+------------------------------------------------------------------+
//| JSON writing helpers                                              |
//+------------------------------------------------------------------+
string DF_Num(const double v, const int digits = 8)
  {
   if(v != v || MathAbs(v) > 1.0e15)
      return("0");
   return(DoubleToString(v, digits));
  }

string DF_Int(const long v)
  {
   return(IntegerToString(v));
  }

//--- make a string safe to embed between double quotes
string DF_Esc(const string s)
  {
   string t = s;
   StringReplace(t, "\\", "/");
   StringReplace(t, "\"", "'");
   StringReplace(t, "\r", " ");
   StringReplace(t, "\n", " ");
   StringReplace(t, "\t", " ");
   return(t);
  }

string DF_Str(const string s)
  {
   return("\"" + DF_Esc(s) + "\"");
  }

//+------------------------------------------------------------------+
//| Timeframes (names match the server: 15m, 1h, 4h, 1d)              |
//+------------------------------------------------------------------+
string DF_TfName(const int tf)
  {
   if(tf == PERIOD_M15)
      return("15m");
   if(tf == PERIOD_H1)
      return("1h");
   if(tf == PERIOD_H4)
      return("4h");
   if(tf == PERIOD_D1)
      return("1d");
   return("");
  }

//--- higher timeframes the server consults for a scan timeframe
void DF_HtfList(const int tf, int &out[])
  {
   ArrayResize(out, 0);
   if(tf == PERIOD_M15)
     {
      ArrayResize(out, 2);
      out[0] = PERIOD_H1;
      out[1] = PERIOD_H4;
     }
   else
      if(tf == PERIOD_H1)
        {
         ArrayResize(out, 2);
         out[0] = PERIOD_H4;
         out[1] = PERIOD_D1;
        }
      else
         if(tf == PERIOD_H4)
           {
            ArrayResize(out, 1);
            out[0] = PERIOD_D1;
           }
  }

//+------------------------------------------------------------------+
//| Platform adapters                                                 |
//+------------------------------------------------------------------+
#ifdef __MQL5__

int DF_Digits(const string symbol)
  {
   return((int)SymbolInfoInteger(symbol, SYMBOL_DIGITS));
  }
double DF_Bid(const string symbol)
  {
   return(SymbolInfoDouble(symbol, SYMBOL_BID));
  }
double DF_Ask(const string symbol)
  {
   return(SymbolInfoDouble(symbol, SYMBOL_ASK));
  }
double DF_Balance()
  {
   return(AccountInfoDouble(ACCOUNT_BALANCE));
  }
double DF_Equity()
  {
   return(AccountInfoDouble(ACCOUNT_EQUITY));
  }
long DF_Login()
  {
   return(AccountInfoInteger(ACCOUNT_LOGIN));
  }
string DF_Company()
  {
   return(AccountInfoString(ACCOUNT_COMPANY));
  }
string DF_Currency()
  {
   return(AccountInfoString(ACCOUNT_CURRENCY));
  }
string DF_Platform()
  {
   return("MT5");
  }
bool DF_InTester()
  {
   return((bool)MQLInfoInteger(MQL_TESTER));
  }
double DF_MinuteVolume(const string symbol)
  {
   return((double)iVolume(symbol, PERIOD_M1, 1));
  }

//--- closed bars as [[time,open,high,low,close,volume],...], oldest first
string DF_BarsJson(const string symbol, const int tf, const int count)
  {
   MqlRates rates[];
   ArraySetAsSeries(rates, false);
   int copied = CopyRates(symbol, (ENUM_TIMEFRAMES)tf, 1, count, rates);
   if(copied <= 0)
      return("[]");
   int digits = DF_Digits(symbol);
   string out = "[";
   for(int i = 0; i < copied; i++)
     {
      if(i > 0)
         out += ",";
      out += "[" + DF_Int((long)rates[i].time) + "," +
             DF_Num(rates[i].open, digits) + "," +
             DF_Num(rates[i].high, digits) + "," +
             DF_Num(rates[i].low, digits) + "," +
             DF_Num(rates[i].close, digits) + "," +
             DF_Int((long)rates[i].tick_volume) + "]";
     }
   return(out + "]");
  }

string DF_SpecJson(const string symbol)
  {
   return("{\"digits\":" + DF_Int(DF_Digits(symbol)) +
          ",\"point\":" + DF_Num(SymbolInfoDouble(symbol, SYMBOL_POINT)) +
          ",\"tick_size\":" + DF_Num(SymbolInfoDouble(symbol, SYMBOL_TRADE_TICK_SIZE)) +
          ",\"tick_value\":" + DF_Num(SymbolInfoDouble(symbol, SYMBOL_TRADE_TICK_VALUE)) +
          ",\"volume_min\":" + DF_Num(SymbolInfoDouble(symbol, SYMBOL_VOLUME_MIN)) +
          ",\"volume_max\":" + DF_Num(SymbolInfoDouble(symbol, SYMBOL_VOLUME_MAX)) +
          ",\"volume_step\":" + DF_Num(SymbolInfoDouble(symbol, SYMBOL_VOLUME_STEP)) +
          ",\"stops_level\":" + DF_Int(SymbolInfoInteger(symbol, SYMBOL_TRADE_STOPS_LEVEL)) + "}");
  }

//--- every open position on the account (any symbol, any magic number)
string DF_PositionsJson()
  {
   string out = "[";
   bool first = true;
   int total = PositionsTotal();
   for(int i = 0; i < total; i++)
     {
      ulong ticket = PositionGetTicket(i);
      if(ticket == 0)
         continue;
      string sym = PositionGetString(POSITION_SYMBOL);
      int digits = DF_Digits(sym);
      long type = PositionGetInteger(POSITION_TYPE);
      if(!first)
         out += ",";
      first = false;
      out += "{\"ticket\":" + DF_Str(DF_Int((long)ticket)) +
             ",\"symbol\":" + DF_Str(sym) +
             ",\"side\":" + DF_Str(type == POSITION_TYPE_BUY ? "buy" : "sell") +
             ",\"lots\":" + DF_Num(PositionGetDouble(POSITION_VOLUME), 2) +
             ",\"open_price\":" + DF_Num(PositionGetDouble(POSITION_PRICE_OPEN), digits) +
             ",\"sl\":" + DF_Num(PositionGetDouble(POSITION_SL), digits) +
             ",\"tp\":" + DF_Num(PositionGetDouble(POSITION_TP), digits) +
             ",\"profit\":" + DF_Num(PositionGetDouble(POSITION_PROFIT) + PositionGetDouble(POSITION_SWAP), 2) +
             ",\"open_time\":" + DF_Int((long)PositionGetInteger(POSITION_TIME)) +
             ",\"comment\":" + DF_Str(PositionGetString(POSITION_COMMENT)) + "}";
     }
   return(out + "]");
  }

//--- trades this EA (by magic number) closed at or after  fromTime
struct SDfClosedRec
  {
   ulong    deal;
   ulong    position;
   string   symbol;
   string   side;
   double   lots;
   double   close_price;
   double   profit;
   datetime close_time;
   double   open_price;
   datetime open_time;
   string   comment;
  };

string DF_ClosedJson(const long magic, const datetime fromTime, datetime &newest, int &count)
  {
   count = 0;
   if(!HistorySelect(fromTime, TimeCurrent() + 60))
      return("[]");
   SDfClosedRec recs[];
   int n = 0;
   int total = HistoryDealsTotal();
//--- pass 1: collect this EA's closing deals (before the selection changes)
   for(int i = 0; i < total; i++)
     {
      ulong dt = HistoryDealGetTicket(i);
      if(dt == 0)
         continue;
      long entry = HistoryDealGetInteger(dt, DEAL_ENTRY);
      if(entry != DEAL_ENTRY_OUT && entry != DEAL_ENTRY_OUT_BY && entry != DEAL_ENTRY_INOUT)
         continue;
      if(HistoryDealGetInteger(dt, DEAL_MAGIC) != magic)
         continue;
      long type = HistoryDealGetInteger(dt, DEAL_TYPE);
      if(type != DEAL_TYPE_BUY && type != DEAL_TYPE_SELL)
         continue;
      ArrayResize(recs, n + 1);
      recs[n].deal = dt;
      recs[n].position = (ulong)HistoryDealGetInteger(dt, DEAL_POSITION_ID);
      recs[n].symbol = HistoryDealGetString(dt, DEAL_SYMBOL);
      //--- the closing deal runs opposite to the position it closes
      recs[n].side = (type == DEAL_TYPE_SELL) ? "buy" : "sell";
      recs[n].lots = HistoryDealGetDouble(dt, DEAL_VOLUME);
      recs[n].close_price = HistoryDealGetDouble(dt, DEAL_PRICE);
      recs[n].profit = HistoryDealGetDouble(dt, DEAL_PROFIT) +
                       HistoryDealGetDouble(dt, DEAL_SWAP) +
                       HistoryDealGetDouble(dt, DEAL_COMMISSION);
      recs[n].close_time = (datetime)HistoryDealGetInteger(dt, DEAL_TIME);
      recs[n].open_price = 0.0;
      recs[n].open_time = 0;
      recs[n].comment = "";
      n++;
     }
//--- pass 2: look up each position's opening deal for price, time and comment
   string out = "[";
   for(int k = 0; k < n; k++)
     {
      if(HistorySelectByPosition(recs[k].position))
        {
         int dn = HistoryDealsTotal();
         for(int j = 0; j < dn; j++)
           {
            ulong d2 = HistoryDealGetTicket(j);
            if(d2 == 0)
               continue;
            if(HistoryDealGetInteger(d2, DEAL_ENTRY) == DEAL_ENTRY_IN)
              {
               recs[k].open_price = HistoryDealGetDouble(d2, DEAL_PRICE);
               recs[k].open_time = (datetime)HistoryDealGetInteger(d2, DEAL_TIME);
               recs[k].comment = HistoryDealGetString(d2, DEAL_COMMENT);
               break;
              }
           }
        }
      int digits = DF_Digits(recs[k].symbol);
      if(count > 0)
         out += ",";
      out += "{\"ticket\":" + DF_Str(DF_Int((long)recs[k].deal)) +
             ",\"position\":" + DF_Str(DF_Int((long)recs[k].position)) +
             ",\"symbol\":" + DF_Str(recs[k].symbol) +
             ",\"side\":" + DF_Str(recs[k].side) +
             ",\"lots\":" + DF_Num(recs[k].lots, 2) +
             ",\"open_price\":" + DF_Num(recs[k].open_price, digits) +
             ",\"close_price\":" + DF_Num(recs[k].close_price, digits) +
             ",\"open_time\":" + DF_Int((long)recs[k].open_time) +
             ",\"close_time\":" + DF_Int((long)recs[k].close_time) +
             ",\"profit\":" + DF_Num(recs[k].profit, 2) +
             ",\"comment\":" + DF_Str(recs[k].comment) + "}";
      count++;
      if(recs[k].close_time > newest)
         newest = recs[k].close_time;
     }
   return(out + "]");
  }

#else // __MQL4__

int DF_Digits(const string symbol)
  {
   return((int)MarketInfo(symbol, MODE_DIGITS));
  }
double DF_Bid(const string symbol)
  {
   return(MarketInfo(symbol, MODE_BID));
  }
double DF_Ask(const string symbol)
  {
   return(MarketInfo(symbol, MODE_ASK));
  }
double DF_Balance()
  {
   return(AccountBalance());
  }
double DF_Equity()
  {
   return(AccountEquity());
  }
long DF_Login()
  {
   return((long)AccountNumber());
  }
string DF_Company()
  {
   return(AccountCompany());
  }
string DF_Currency()
  {
   return(AccountCurrency());
  }
string DF_Platform()
  {
   return("MT4");
  }
bool DF_InTester()
  {
   return(IsTesting());
  }
double DF_MinuteVolume(const string symbol)
  {
   return((double)iVolume(symbol, PERIOD_M1, 1));
  }

//--- closed bars as [[time,open,high,low,close,volume],...], oldest first
string DF_BarsJson(const string symbol, const int tf, const int count)
  {
   int avail = iBars(symbol, tf) - 1;
   int n = MathMin(count, avail);
   if(n <= 0)
      return("[]");
   int digits = DF_Digits(symbol);
   string out = "[";
   for(int sh = n; sh >= 1; sh--)
     {
      if(sh < n)
         out += ",";
      out += "[" + DF_Int((long)iTime(symbol, tf, sh)) + "," +
             DF_Num(iOpen(symbol, tf, sh), digits) + "," +
             DF_Num(iHigh(symbol, tf, sh), digits) + "," +
             DF_Num(iLow(symbol, tf, sh), digits) + "," +
             DF_Num(iClose(symbol, tf, sh), digits) + "," +
             DF_Int((long)iVolume(symbol, tf, sh)) + "]";
     }
   return(out + "]");
  }

string DF_SpecJson(const string symbol)
  {
   return("{\"digits\":" + DF_Int(DF_Digits(symbol)) +
          ",\"point\":" + DF_Num(MarketInfo(symbol, MODE_POINT)) +
          ",\"tick_size\":" + DF_Num(MarketInfo(symbol, MODE_TICKSIZE)) +
          ",\"tick_value\":" + DF_Num(MarketInfo(symbol, MODE_TICKVALUE)) +
          ",\"volume_min\":" + DF_Num(MarketInfo(symbol, MODE_MINLOT)) +
          ",\"volume_max\":" + DF_Num(MarketInfo(symbol, MODE_MAXLOT)) +
          ",\"volume_step\":" + DF_Num(MarketInfo(symbol, MODE_LOTSTEP)) +
          ",\"stops_level\":" + DF_Num(MarketInfo(symbol, MODE_STOPLEVEL), 0) + "}");
  }

//--- every open market position on the account (any symbol, any magic number)
string DF_PositionsJson()
  {
   string out = "[";
   bool first = true;
   int total = OrdersTotal();
   for(int i = 0; i < total; i++)
     {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_TRADES))
         continue;
      int type = OrderType();
      if(type != OP_BUY && type != OP_SELL)
         continue;
      string sym = OrderSymbol();
      int digits = DF_Digits(sym);
      if(!first)
         out += ",";
      first = false;
      out += "{\"ticket\":" + DF_Str(DF_Int((long)OrderTicket())) +
             ",\"symbol\":" + DF_Str(sym) +
             ",\"side\":" + DF_Str(type == OP_BUY ? "buy" : "sell") +
             ",\"lots\":" + DF_Num(OrderLots(), 2) +
             ",\"open_price\":" + DF_Num(OrderOpenPrice(), digits) +
             ",\"sl\":" + DF_Num(OrderStopLoss(), digits) +
             ",\"tp\":" + DF_Num(OrderTakeProfit(), digits) +
             ",\"profit\":" + DF_Num(OrderProfit() + OrderSwap() + OrderCommission(), 2) +
             ",\"open_time\":" + DF_Int((long)OrderOpenTime()) +
             ",\"comment\":" + DF_Str(OrderComment()) + "}";
     }
   return(out + "]");
  }

//--- trades this EA (by magic number) closed at or after  fromTime
string DF_ClosedJson(const long magic, const datetime fromTime, datetime &newest, int &count)
  {
   count = 0;
   string out = "[";
   int total = OrdersHistoryTotal();
   for(int i = 0; i < total; i++)
     {
      if(!OrderSelect(i, SELECT_BY_POS, MODE_HISTORY))
         continue;
      if(OrderMagicNumber() != magic)
         continue;
      int type = OrderType();
      if(type != OP_BUY && type != OP_SELL)
         continue;
      datetime ct = OrderCloseTime();
      if(ct <= 0 || ct < fromTime)
         continue;
      string sym = OrderSymbol();
      int digits = DF_Digits(sym);
      if(count > 0)
         out += ",";
      out += "{\"ticket\":" + DF_Str(DF_Int((long)OrderTicket())) +
             ",\"position\":" + DF_Str(DF_Int((long)OrderTicket())) +
             ",\"symbol\":" + DF_Str(sym) +
             ",\"side\":" + DF_Str(type == OP_BUY ? "buy" : "sell") +
             ",\"lots\":" + DF_Num(OrderLots(), 2) +
             ",\"open_price\":" + DF_Num(OrderOpenPrice(), digits) +
             ",\"close_price\":" + DF_Num(OrderClosePrice(), digits) +
             ",\"open_time\":" + DF_Int((long)OrderOpenTime()) +
             ",\"close_time\":" + DF_Int((long)ct) +
             ",\"profit\":" + DF_Num(OrderProfit() + OrderSwap() + OrderCommission(), 2) +
             ",\"comment\":" + DF_Str(OrderComment()) + "}";
      count++;
      if(ct > newest)
         newest = ct;
     }
   return(out + "]");
  }

#endif

//+------------------------------------------------------------------+
//| The bridge                                                        |
//+------------------------------------------------------------------+
class CDeltaForgeBridge
  {
private:
   string            m_url;
   string            m_key;
   int               m_timeout;
   long              m_magic;
   string            m_symbol;
   string            m_version;
   string            m_lastError;
   int               m_lastStatus;
   bool              m_online;
   datetime          m_lastErrLog;
   datetime          m_lastClosed;
   string            m_closedVar;
   SDfServerConfig   m_cfg;

   string            IdentityJson();
   bool              Post(const string path, const string body, string &response);
   void              ParseConfig(const string json);
   void              LogError(const string msg);

public:
                     CDeltaForgeBridge();
   void              Init(const string url, const string apiKey, const int timeoutMs,
                          const string symbol, const long magic, const string version);
   bool              Register();
   bool              Heartbeat();
   bool              RequestDecision(const int tf, const int bars, const int htfBars, SDfDecision &d);
   bool              ReportClosedTrades();

   bool              Online() const { return(m_online); }
   string            LastError() const { return(m_lastError); }
   SDfServerConfig   Config() const { return(m_cfg); }
   bool              Anomaly() const { return(m_cfg.anomaly); }
  };

CDeltaForgeBridge::CDeltaForgeBridge()
  {
   m_timeout = 5000;
   m_lastStatus = 0;
   m_online = false;
   m_lastErrLog = 0;
   m_lastClosed = 0;
   m_cfg.valid = false;
   m_cfg.trading_enabled = true;
   m_cfg.anomaly = false;
   m_cfg.anomaly_reason = "";
   m_cfg.trail_enabled = true;
   m_cfg.trail_type = 0;
   m_cfg.trail_atr_mult = 2.0;
   m_cfg.trail_atr_period = 14;
   m_cfg.trail_percent = 1.5;
   m_cfg.trail_dollar = 30.0;
   m_cfg.trail_time_mins = 60;
   m_cfg.trail_volatility_mult = 1.5;
  }

void CDeltaForgeBridge::Init(const string url, const string apiKey, const int timeoutMs,
                             const string symbol, const long magic, const string version)
  {
   m_url = url;
//--- tolerate a trailing slash in the input
   while(StringLen(m_url) > 0 && StringGetCharacter(m_url, StringLen(m_url) - 1) == '/')
      m_url = StringSubstr(m_url, 0, StringLen(m_url) - 1);
   m_key = apiKey;
   m_timeout = timeoutMs;
   m_symbol = symbol;
   m_magic = magic;
   m_version = version;
//--- remember which closed trades were already reported, across EA restarts
   m_closedVar = "DF_LastClosed_" + IntegerToString((long)DF_Login()) + "_" + IntegerToString(magic);
   if(GlobalVariableCheck(m_closedVar))
      m_lastClosed = (datetime)GlobalVariableGet(m_closedVar);
   else
     {
      m_lastClosed = TimeCurrent();
      GlobalVariableSet(m_closedVar, (double)m_lastClosed);
     }
  }

void CDeltaForgeBridge::LogError(const string msg)
  {
   m_lastError = msg;
//--- one log line per minute at most, so an offline API does not flood the journal
   if(TimeLocal() - m_lastErrLog >= 60)
     {
      Print("DeltaForge API: ", msg);
      m_lastErrLog = TimeLocal();
     }
  }

string CDeltaForgeBridge::IdentityJson()
  {
   return("\"platform\":" + DF_Str(DF_Platform()) +
          ",\"account\":" + DF_Str(DF_Int(DF_Login())) +
          ",\"symbol\":" + DF_Str(m_symbol) +
          ",\"magic\":" + DF_Int(m_magic) +
          ",\"version\":" + DF_Str(m_version) +
          ",\"broker\":" + DF_Str(DF_Company()) +
          ",\"currency\":" + DF_Str(DF_Currency()));
  }

bool CDeltaForgeBridge::Post(const string path, const string body, string &response)
  {
   char data[];
   char result[];
   string resHeaders = "";
   int sz = StringToCharArray(body, data, 0, WHOLE_ARRAY, CP_UTF8);
   if(sz > 0)
      ArrayResize(data, sz - 1);   // drop the terminating zero
   string headers = "Content-Type: application/json\r\n" +
                    "X-DeltaForge-EA-Key: " + m_key + "\r\n";
   ResetLastError();
   int status = WebRequest("POST", m_url + path, headers, m_timeout, data, result, resHeaders);
   if(status == -1)
     {
      m_online = false;
      m_lastStatus = 0;
      LogError("WebRequest failed (error " + IntegerToString(GetLastError()) +
               "). Is the API running, and is " + m_url +
               " allowed under Tools > Options > Expert Advisors?");
      return(false);
     }
   m_lastStatus = status;
   response = CharArrayToString(result, 0, WHOLE_ARRAY, CP_UTF8);
   if(status < 200 || status >= 300)
     {
      m_online = (status < 500);   // the server answered, even if it said no
      if(status == 401)
         LogError("API rejected the key (HTTP 401). Set InpApiKey to the value from GET /api/ea/key.");
      else
         LogError("API returned HTTP " + IntegerToString(status) + " for " + path + ": " +
                  StringSubstr(response, 0, 160));
      return(false);
     }
   m_online = true;
   return(true);
  }

void CDeltaForgeBridge::ParseConfig(const string json)
  {
   if(DF_FindValue(json, "trading_enabled") < 0)
      return;
   m_cfg.valid = true;
   m_cfg.trading_enabled = DF_GetBool(json, "trading_enabled", true);
   m_cfg.trail_enabled = DF_GetBool(json, "trail_enabled", m_cfg.trail_enabled);
   m_cfg.trail_type = (int)DF_GetNum(json, "trail_type", m_cfg.trail_type);
   m_cfg.trail_atr_mult = DF_GetNum(json, "trail_atr_mult", m_cfg.trail_atr_mult);
   m_cfg.trail_atr_period = (int)DF_GetNum(json, "trail_atr_period", m_cfg.trail_atr_period);
   m_cfg.trail_percent = DF_GetNum(json, "trail_percent", m_cfg.trail_percent);
   m_cfg.trail_dollar = DF_GetNum(json, "trail_dollar", m_cfg.trail_dollar);
   m_cfg.trail_time_mins = (int)DF_GetNum(json, "trail_time_mins", m_cfg.trail_time_mins);
   m_cfg.trail_volatility_mult = DF_GetNum(json, "trail_volatility_mult", m_cfg.trail_volatility_mult);
//--- only heartbeat replies carry the anomaly flag
   if(DF_FindValue(json, "anomaly") >= 0)
     {
      m_cfg.anomaly = DF_GetBool(json, "anomaly", false);
      m_cfg.anomaly_reason = DF_GetStr(json, "anomaly_reason", "");
     }
  }

bool CDeltaForgeBridge::Register()
  {
   string body = "{" + IdentityJson() +
                 ",\"balance\":" + DF_Num(DF_Balance(), 2) +
                 ",\"equity\":" + DF_Num(DF_Equity(), 2) + "}";
   string resp = "";
   if(!Post("/api/ea/register", body, resp))
      return(false);
   ParseConfig(resp);
   return(true);
  }

bool CDeltaForgeBridge::Heartbeat()
  {
   string body = "{" + IdentityJson() +
                 ",\"balance\":" + DF_Num(DF_Balance(), 2) +
                 ",\"equity\":" + DF_Num(DF_Equity(), 2) +
                 ",\"bid\":" + DF_Num(DF_Bid(m_symbol), DF_Digits(m_symbol)) +
                 ",\"ask\":" + DF_Num(DF_Ask(m_symbol), DF_Digits(m_symbol)) +
                 ",\"volume\":" + DF_Num(DF_MinuteVolume(m_symbol), 0) +
                 ",\"positions\":" + DF_PositionsJson() + "}";
   string resp = "";
   if(!Post("/api/ea/heartbeat", body, resp))
      return(false);
   ParseConfig(resp);
   return(true);
  }

bool CDeltaForgeBridge::RequestDecision(const int tf, const int bars, const int htfBars, SDfDecision &d)
  {
   d.ok = false;
   d.direction = 0;
   d.reason = "";
   d.decision_id = "";
   d.confluence = 0.0;
   d.ml_score = 0.0;
   d.probability = 0.0;
   d.votes_buy = 0;
   d.votes_sell = 0;
   d.total = 0;
   d.hits = "";
   d.entry = 0.0;
   d.sl = 0.0;
   d.tp = 0.0;
   d.lots = 0.0;

   string tfName = DF_TfName(tf);
   if(tfName == "")
     {
      LogError("Unsupported timeframe for the API (use M15, H1, H4 or D1).");
      return(false);
     }
//--- closed bars for the scan timeframe and its higher timeframes
   string barsJson = "{" + DF_Str(tfName) + ":" + DF_BarsJson(m_symbol, tf, bars);
   int htfs[];
   DF_HtfList(tf, htfs);
   for(int i = 0; i < ArraySize(htfs); i++)
      barsJson += "," + DF_Str(DF_TfName(htfs[i])) + ":" + DF_BarsJson(m_symbol, htfs[i], htfBars);
   barsJson += "}";

   int digits = DF_Digits(m_symbol);
   string body = "{" + IdentityJson() +
                 ",\"timeframe\":" + DF_Str(tfName) +
                 ",\"balance\":" + DF_Num(DF_Balance(), 2) +
                 ",\"equity\":" + DF_Num(DF_Equity(), 2) +
                 ",\"bid\":" + DF_Num(DF_Bid(m_symbol), digits) +
                 ",\"ask\":" + DF_Num(DF_Ask(m_symbol), digits) +
                 ",\"spec\":" + DF_SpecJson(m_symbol) +
                 ",\"positions\":" + DF_PositionsJson() +
                 ",\"bars\":" + barsJson + "}";
   string resp = "";
   if(!Post("/api/ea/signal", body, resp))
      return(false);
   ParseConfig(resp);

   d.direction = (int)DF_GetNum(resp, "direction", 0);
   d.reason = DF_GetStr(resp, "reason", "");
   d.decision_id = DF_GetStr(resp, "decision_id", "");
   d.confluence = DF_GetNum(resp, "confluence", 0.0);
   d.ml_score = DF_GetNum(resp, "ml_score", 0.0);
   d.probability = DF_GetNum(resp, "probability", 0.0);
   d.votes_buy = (int)DF_GetNum(resp, "votes_buy", 0);
   d.votes_sell = (int)DF_GetNum(resp, "votes_sell", 0);
   d.total = (int)DF_GetNum(resp, "total", 0);
   d.hits = DF_GetStr(resp, "hits", "");
   d.entry = DF_GetNum(resp, "entry", 0.0);
   d.sl = DF_GetNum(resp, "sl", 0.0);
   d.tp = DF_GetNum(resp, "tp", 0.0);
   d.lots = DF_GetNum(resp, "lots", 0.0);
   d.ok = true;
   return(true);
  }

//--- send trades closed since the last successful report; the server ignores repeats
bool CDeltaForgeBridge::ReportClosedTrades()
  {
   datetime newest = m_lastClosed;
   int count = 0;
//--- overlap by one minute so a trade closed in the same second is never missed
   string closed = DF_ClosedJson(m_magic, m_lastClosed - 60, newest, count);
   if(count == 0)
      return(true);
   string body = "{" + IdentityJson() + ",\"closed\":" + closed + "}";
   string resp = "";
   if(!Post("/api/ea/trades", body, resp))
      return(false);
   if(newest > m_lastClosed)
     {
      m_lastClosed = newest;
      GlobalVariableSet(m_closedVar, (double)m_lastClosed);
     }
   return(true);
  }

#endif // DELTAFORGE_BRIDGE_MQH

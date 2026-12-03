"""
File    : c02_tbsp_agent_20261127_v02.ipynb
Chapter : 02 - tool_use / tablespace check for ibm db2 dpf
Purpose : The script is used to check the tablespace used percentage for IBM DPF DB2 system. The script builds on c02_ibm_db2_dpf_tbspc_check_20261121_v04.
Input   : User alias to be used for querying the db, by default it is RO
Output  : The script returns the partition number, tablespace_name, tabelspace type, tablespace used percentage to claude and in turn claude processes them and prints the necessary recommendations
Created : 2026-11-27
Version : v02
Changes :
    v01 2026-11-27 first version
    v02 2026-12-02 second version
"""

# ===== I: Imports =====
import sys
sys.path.insert(0, "/lab/repo") # so Python can find labkit in /lab/repo
from labkit.config import db2_dsn, client as make_client, MODEL
import ibm_db
import json

# ===== C: Constants =====
# UPPER_CASE names. No magic numbers further down the file.
DB_ALIAS="RO"
#DB_ALIAS="R1"
TBSP_QUERY="""SELECT    DBPARTITIONNUM
             ,    VARCHAR(TBSP_NAME, 30) AS TBSP_NAME
             ,    VARCHAR(TBSP_TYPE, 10) AS TBSP_TYPE
             ,    CASE   WHEN TBSP_TYPE='SMS' THEN NULL   WHEN TBSP_TOTAL_PAGES > 0      THEN DEC((TBSP_USED_PAGES * 100.0) / TBSP_TOTAL_PAGES, 5, 2)     ELSE 0    END AS PCT_USED
              FROM TABLE(MON_GET_TABLESPACE('', -2)) AS T  ORDER BY TBSP_NAME, DBPARTITIONNUM"""
TOOLS=[{"name": "get_tablespace_usage", 
        "description": "the tool returns (partition, name, type, pct_used), Use this tool when you need to check the used space percentage amongst the tablespace in DB2 LUW DPF DB. The pct_used is null for SMS tablespaces, because they grow on demand and a percentage isn't meaningful.",
        "input_schema" : {"type" : "object", "properties" : {}}
       }]
MAX_TOKENS=1024
MAX_ITERS=4

#/lab/repo/labkit/config.py supplies MODEL, client function, DB2 config & secrets

# ===== F: Functions =====
def add_user_message(messages, content):
    """Append a user turn to messages."""
    user_message = {"role": "user", "content": content}
    messages.append(user_message)

def add_assistant_message(messages, content):
    """Append a assistant turn to messages."""
    assistant_message = {"role": "assistant", "content": content}
    messages.append(assistant_message)

def chat(client, messages):
    """Send the conversation to Claude with TOOLS and return the full response."""
    response = client.messages.create(
        model=MODEL,
        max_tokens=MAX_TOKENS,
        messages=messages,
        tools=TOOLS,
    )
    return response

def get_connection(alias):
    """Return an ibm_db connection for the given alias"""
    conn = ibm_db.connect(db2_dsn(alias), "", "")
    return conn
    
def fetch_tablespaces(conn):
    """Return a list of (partition, name, type, pct_used) tuples"""
    stmt = ibm_db.exec_immediate(conn, TBSP_QUERY)
    rows=ibm_db.fetchall(stmt)
    return rows        

def get_tablespace_usage(alias):
    """Return a list of dicts, one per tablespace per partition."""
    conn=get_connection(alias)
    try:
        keys=["partition", "name", "type", "pct_used"]
        rows=fetch_tablespaces(conn)
        data=[dict(zip(keys, row)) for row in rows]
        for result in data:
            if result["pct_used"] is not None:
                result["pct_used"]=float(result["pct_used"])
        return data
    finally:
        ibm_db.close(conn)

def run_tool(name, tool_input):
    """Run the named tool and return (result as JSON text, is_error)."""
    if name=="get_tablespace_usage":
        try:
            result_text=json.dumps(get_tablespace_usage(DB_ALIAS))
            is_error=False
            return (result_text,is_error)
        except Exception as e:
            result_text=f"The tool failed with exception: {type(e).__name__}: {e}"
            is_error=True
            return (result_text,is_error)
    else:
        result_text=f"In correct tool call {name}, supported tool call is get_tablespace_usage"
        is_error=True
        return (result_text,is_error)

def run_tools(response):
    """Run every tool Claude requested and return a list of tool_result blocks."""
    results=[]
    for block in response.content:
        if block.type=="tool_use":
            result_text,is_error=run_tool(block.name,block.input)
            results.append({
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": result_text,
                "is_error": is_error,
            })
    return results


def show_results(results):
    """Print the final results."""
    print(f"{results}")

def show_messages(messages):
    """Print the turn number, role, and content summary for each message."""
    for turn, msg in enumerate(messages, start=1):
        role = msg["role"]
        content = msg["content"]
        print(f"Turn {turn} ({role}):")

        if isinstance(content, str):
            preview = content[:50] + ("..." if len(content) > 50 else "")
            print(f"  {preview}")
        else:
            for block in content:
                if isinstance(block, dict):
                    b_type = block.get("type")
                    b_id = block.get("id") or block.get("tool_use_id")
                else:
                    b_type = getattr(block, "type", None)
                    b_id = getattr(block, "id", None) or getattr(block, "tool_use_id", None)

                if b_id:
                    print(f"  - {b_type} (id: {b_id})")
                else:
                    print(f"  - {b_type}")


def run_agent(client, usrprompt):
    """ run the actual agent routine and generate the result & print one line per iteration"""
    messages=[]
    add_user_message(messages, usrprompt)
    for iteration in range(1, MAX_ITERS + 1):
        response = chat(client, messages)
        add_assistant_message(messages, response.content)
        print (f"iter {iteration} | stop_reason={response.stop_reason}")
        if response.stop_reason=="tool_use":
            results=run_tools(response)
            add_user_message(messages, results)
        elif response.stop_reason=="end_turn":
            text_blocks = []
            for block in response.content:
                if block.type == "text":
                    text_blocks.append(block.text)
            #show_messages(messages) # activate for triaging
            return "\n".join(text_blocks)
        elif response.stop_reason=="max_tokens":
            return f"TRUNCATED: reply hit max_token={MAX_TOKENS}"
        else:
            return f"stopped: {response.stop_reason}"
    return f"HIT ITERATION LIMIT ( {MAX_ITERS} )"


# ===== M: Main =====
def main():
    client = make_client()
    answer=run_agent(client, "Are any tablespace full?")
    show_results(answer)


if __name__ == "__main__":
    main()

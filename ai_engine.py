import google.generativeai as genai
import mysql.connector
import os
from dotenv import load_dotenv
import json

load_dotenv()

def connect_database():
    connector = mysql.connector.connect(
        host=os.getenv('DB_HOST'),
        user=os.getenv('DB_USER'),
        password=os.getenv('DB_PASSWORD'),
        database=os.getenv('DB_DATABASE')
    )
    return connector
 
def generate_response(question):
    query = get_query(question)
    # print("*" * 50 + "QUERY" + "*" * 50)
    # print(query)
    # print("*" * 50 + "QUERY" + "*" * 50)
    query_output = get_query_results_from_database(query)
    # print("*" * 50 + "QUERY OUTPUT" + "*" * 50)
    # print(query_output)
    # print("*" * 50 + "QUERY OUTPUT" + "*" * 50)
    retry_query_prompt = build_answer_prompt(question, query, query_output)
    # print("*" * 50 + "RETRY QUERY PROMPT" + "*" * 50)
    # print(retry_query_prompt)
    # print("*" * 50 + "RETRY QUERY PROMPT" + "*" * 50)
    generated_query = query_gemini_ai(retry_query_prompt)
    # print("*" * 50 + "GENERATED QUERY" + "*" * 50)
    # print(generated_query)
    # print("*" * 50 + "GENERATED QUERY" + "*" * 50)
    return generated_query.strip().strip('"')
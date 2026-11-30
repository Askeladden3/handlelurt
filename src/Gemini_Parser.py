import os
import json
import time
import requests
import sys
from bs4 import BeautifulSoup
import numpy as np
import math
import pandas as pd
from google import genai
from google.genai import errors
from PIL import Image
from pydantic_models import FlyerBatch
from flyer_analysis import google_analysis, openAI_analysis


def Gemini_parser(BUTIKKER, AI_models, params):
    '''Sends API calls to extract food items from grocery flyers'''

    all_deals = ['standard_deal', 'percentage_deal', 'bogo_deal']


    if params["model_provider"] == "google":
        API_KEY = os.environ["GEMINI_API_KEY"]
    else:
        API_KEY = "key"
    JSON_OUTPUT_FOLDER = params['JSON_OUTPUT_FOLDER']
    add_website_json, add_tmp_json, = params['add_website_JSON'], params['add_tmp_json']
    batchsize, prev_failed_batches = params['batchsize'], params['prev_failed_batches']


    max_retries = 3

    RPD_tol = 0.8 #Tall mellom 0 og 1, angir (1- andel) av RPD-1 som går til "redundancy", og angir dermed også batchsize
    failed_batches = dict()

    if not API_KEY:
        sys.exit("ERROR: API_KEY not found in environment variables!")
    else:
        print("API_KEY is present (value hidden).")

    IMAGE_INPUT_FOLDER = f"temp_output/bilder"

    try:
        os.mkdir(JSON_OUTPUT_FOLDER)
    except:
        pass

    with open('prompts.txt', 'r', encoding='utf-8') as f:
        prompt = f.read()
    
    def save_to_json(data : pd.DataFrame, filename):
        """Saves a list of data to a JSON file"""
        try:
            data.to_json(filename, force_ascii=False, orient='records', indent=4)
            print(f"Successfully saved {len(data)} items to '{filename}'.")
        except IOError as e:
            print(f"Error writing to output file '{filename}': {e}")

    def analyze_flyer_batch(flyer_batch, model, batchidx = None, n_batches=None):
                batch_image_list = list()
                batch_n = batchidx+1
            
                # Går igjennom hver flyer-objekt i listen og legger til bildedata
                for flyer_page in flyer_batch:
                    try:
                        #"Image index" refererer egentlig til sidetall i kundeavisen, men denne formuleringen er bedre for LLM-forståelse
                        batch_image_list.append(f"Image index {flyer_page.page_number}, Store {flyer_page.store}:")
                        batch_image_list.append(Image.open(flyer_page.img_path))
                    except IOError as e:
                        print(f"Skipping file due to error: {flyer_page.img_path} - {e}")
                        continue
    
                if not batch_image_list:
                    print("No valid images to process.")
                    return None
    
    
                errorFlag = False
                attempt = 0
                while attempt < (max_retries):
    
                    model.n_calls += 1
    
                    try:
                        
                        contents = [prompt,batch_image_list]

                        if params["model_provider"] == "google":
                            response = google_analysis(API_KEY, model, contents, FlyerBatch)
                        else:
                            response = openAI_analysis(API_KEY, model, contents, FlyerBatch)

                        print(json.loads(response)['deals'])

                        #LLM formaterer alle deals inn i en key "flyers", så må hente faktisk respons fra den keyen her
                        batch_deal_df = pd.DataFrame(json.loads(response)['deals'])
                        if not batch_deal_df.empty:
                            batch_deal_df = batch_deal_df.rename(columns={"image_index":"page_number"})
                            try:
                                batch_deal_df.loc[batch_deal_df['category'] == 'eggs', 'unit'] = 'stk'
                            except:
                                pass
                        print(f'\nDeals successfully extracted from batch nr. {batch_n} ({flyer_batch[0].store} | {flyer_batch[-1].store})')
                        return batch_deal_df
    
                    except errors.APIError as e:
                            if e.code == 429:   
                                model.is_exhausted = True
                                print(f"Error 429 recieved. Now stopping the use of {model.name}.")
                                return None
                            elif e.code == 503:
                                print("Error for high demand recieved. WIll now wait 25 extra seconds between each try.")
                                model.in_high_demand = True
                                attempt += 1
                            else: 
                                print(f"  API request failed (attempt {attempt + 1}/{max_retries}): {e}")
                                attempt += 1
                    except Exception as e:
                        print(f"  API request failed (attempt {attempt + 1}/{max_retries}): {e}")
                        attempt += 1
    
                    if attempt < max_retries - 1:
                        if model.in_high_demand:
                            time.sleep(25)
                        time.sleep(5)
                    else:
                        print(f"  Final API request failed. Response: {response.text if 'response' in locals() else 'No response'}")
                        errorFlag = True
                    
                        attempt += 1
                    if errorFlag:
                        print(f'\n\n Batch nr {batch_n} of {n_batches} has not been processed. Moving on to next batch.\n\n')
                        failed_batches[(batchidx, n_batches)] = flyer_batch
                        return None
                    
    
    
                return None
            

    def process_all_flyers(batchsize=batchsize):
        """
        Main function to loop through all images, process them, and save the
        consolidated results to multiple JSON files based on deal type.
        """

        class flyer():
            '''Generell flyer-klasse. Tar inn store, acquired_date, page_number, category_key og img_path.
            '''

            def __init__(self, prop):
                self.store = prop['store']
                self.page_number = prop['page_number']
                self.img_path = prop['img_path']
            
            def __repr__(self):
                return f"({self.store}-{self.page_number})"
        

        ALL_DEALS_DF = None        
        if add_tmp_json or add_website_json:

            tmp_df_list = []
            for category in all_deals:
                data = pd.read_json(f'{JSON_OUTPUT_FOLDER}/{category}.json', encoding='utf-8')
                data['deal_type'] = category
                tmp_df_list.append(data)

            ALL_DEALS_DF = pd.concat(tmp_df_list, ignore_index=True)
            print(f"Number of items before start of parsing is {len(ALL_DEALS_DF)}. Does it seem correct? \n\n")
            time.sleep(5)


        
        if not os.path.exists(IMAGE_INPUT_FOLDER):
            print("Please add your flyer images to folder and run the script again.")
            sys.exit()

        if not os.path.exists(JSON_OUTPUT_FOLDER):
            print(f"Creating output folder: {JSON_OUTPUT_FOLDER}")
            os.makedirs((JSON_OUTPUT_FOLDER))
            print("Output folder created. Continuing.")
        else:
            print(f"file path {JSON_OUTPUT_FOLDER} already exists, continuing script... \n")


        batch_image_dict = dict()
        full_flyer_list = list()
        n_images = 0
        for f in os.listdir(IMAGE_INPUT_FOLDER):
            if f.lower().endswith(('.png', '.jpg', '.jpeg')):
                for shop in BUTIKKER:
                    if shop in f:
                        prop = {
                            'store': shop,
                            'page_number': f.split('_')[-1].split('.')[0],
                            'img_path': os.path.join(IMAGE_INPUT_FOLDER, f)
                            }
                        
                        curr_flyer = flyer(prop)
                        if shop in batch_image_dict:
                            batch_image_dict[shop].append(curr_flyer)
                        else:
                            batch_image_dict[shop] = [curr_flyer]
                        full_flyer_list.append(curr_flyer)
                        n_images += 1
                        break

        if not batch_image_dict:
            print(f"No image files found in '{IMAGE_INPUT_FOLDER}'.")
            return
        

        print(f"{n_images} bilder skal behandles.")


        model = AI_models[0]


        if batchsize is None:
            batchsize = math.ceil(len(full_flyer_list)/(RPD_tol*model.rate_limit))


        n_batches = math.ceil(len(full_flyer_list)/batchsize)
        print(f'Number of batches to be processed: {n_batches}\n')
        batched_flyer_list = np.array_split(full_flyer_list, n_batches)
        for idx, flyer_batch in enumerate(batched_flyer_list):
            if prev_failed_batches and idx + 1 not in prev_failed_batches:
                continue
            deals_df = analyze_flyer_batch(flyer_batch, model, batchidx=idx, n_batches = n_batches)
            if model.is_exhausted:
                model_idx = AI_models.index(model)
                if model_idx == len(AI_models)-1:
                    print('Alle AI-modeller brukt opp. Må stoppe prosessen her.')
                    remaining_batches = full_flyer_list[idx+1:]
                    failed_batches.extend(remaining_batches)
                    break
                else:
                    model = AI_models[model_idx+1]
                    print(f"Switched to model: {model.name}")
                    deals_df = analyze_flyer_batch(flyer_batch, model, batchidx=idx, n_batches = n_batches)

            if deals_df is None:
                deals_df = pd.DataFrame([])
            if not deals_df.empty:
                deals_df['AI_model_used'] = model.id
            if ALL_DEALS_DF is None:
                ALL_DEALS_DF = deals_df
            else:
                ALL_DEALS_DF = pd.concat([ALL_DEALS_DF, deals_df], ignore_index=True)
            grouped_dfs = {key : group for key, group in ALL_DEALS_DF.groupby('deal_type')}
            print("  Saving current progress to files...")
            for category_key, df in grouped_dfs.items():
                #Fjerner duplikatvarer fra samme butikk
                df['name_lowercase'] = df['name'].str.lower()
                df.drop_duplicates(subset=['store', 'name_lowercase'], keep='first', ignore_index=True, inplace = True)
                df.drop(columns=['name_lowercase'], inplace=True)

                where_gram = df['unit'] == 'g'
                where_ml = df['unit'] == 'ml'
                df.loc[where_gram, 'total_mass'] = df.loc[where_gram, 'total_mass'].apply(lambda x: x/1000)
                df.loc[where_ml, 'total_mass'] = df.loc[where_ml, 'total_mass'].apply(lambda x: x/1000)
                df.loc[where_gram, 'unit'] = 'kg'
                df.loc[where_ml, 'unit'] = 'L'

                save_to_json(df.dropna(axis=1, how='all'), f"{JSON_OUTPUT_FOLDER}/{category_key}.json")



        if failed_batches:
            final_nbatch_list = []
            print(f'ALLE MISLYKKEDE BATCHES: \n\n')
            for (idx, n_batches), batch in failed_batches.items():
                print(f'batch {idx+1}/{n_batches}: ', batch)
                final_nbatch_list.append(idx+1)
            print('Liste med alle failed batchnr (ikke idx): ', final_nbatch_list)
        print("\nProcessing complete.")


    process_all_flyers()
import pytest

from eumdac.tailor_models import RegionOfInterest, Filter, Quicklook
from eumdac.cli import json_clean_unwrap, json_to_yaml



# Unit Tests for functions

def test_json_clean_unwrap():
    # Chain that includes all types 
    chain_dic = {
        'id': 'test_chain', 'product': 'HRSEVIRI', 'format': 'geotiff', 'name': 'test_chain', 
        'description': '', 'aggregation': None, 'projection': 'mercator', 
        'roi': RegionOfInterest(id=None, name=None, NSWE=[54, 47, 6, 15], description=None), 
        'filter': Filter(id=None, bands=['channel_3', 'channel_2', 'channel_1'], name=None, product=None), 
        'quicklook': Quicklook(id=None, name=None, resample_method=None, stretch_method='min_max', 
        product=None, format='png_rgb', nodatacolor=None, filter=Filter(id=None, 
        bands=['channel_3', 'channel_2', 'channel_1'], name=None, product=None), x_size=None, y_size=None), 
        'resample_method': 'bilinear', 'resample_resolution': [500, 500], 'compression': {'format': 'zip'}, 
        'xrit_segments': None
        }
    output = json_clean_unwrap(chain_dic)
    expected = {
        'id': 'test_chain', 'product': 'HRSEVIRI', 'format': 'geotiff', 'name': 'test_chain', 
        'description': '', 'projection': 'mercator', 'roi': {'NSWE': [54, 47, 6, 15]}, 
        'filter': {'bands': ['channel_3', 'channel_2', 'channel_1']}, 
        'quicklook': {'stretch_method': 'min_max', 'format': 'png_rgb', 
        'filter': {'bands': ['channel_3', 'channel_2', 'channel_1']}}, 'resample_method': 'bilinear', 
        'resample_resolution': [500, 500], 'compression': {'format': 'zip'}
        }
    assert output == expected


def test_json_to_yaml():
    chain_dic = {
        'id': 'test_chain', 'product': 'HRSEVIRI', 'format': 'geotiff', 'name': 'Test Chain',
        'roi': {'NSWE': [42, 36, -9, -7]}
        }
    output = json_to_yaml(chain_dic)
    expected = "{id: test_chain, product: HRSEVIRI, format: geotiff, name: Test Chain, roi: {NSWE: [42, 36, -9, -7]}}"
    assert output[:-1] == expected # [:-1] removes the last \n



# TAILOR - Customisation tests
# 5.3 TAILOR.TC.3 – Managing customisation resources

import subprocess
eumdac = "eumdac"
debug_var = ""#" --debug"

def remove_whitespace(text):
    return ' '.join(text.split())


def test_tailor_tc3_1_2_resources_show_all_ids_verbosity():
    resources = ["chains", "filters", "rois", "quicklooks"]
    for res in resources:
        # IDs simple
        command_1 = f"{eumdac} tailor resources {res}" + debug_var
        print("\ncommand_1:", command_1)
        run_command_1 = subprocess.check_output(command_1, shell=True, text=True)
        print("\nrun_command_1:", run_command_1)
        # [3: ] Ignores first info lines to focus on the number of resources. Debug lines are ingored.
        output_ids_len = len(run_command_1.strip().split('\n')[3:]) 
        print(f"\nobserved_number_of_ids:", output_ids_len)

        # IDs verbose
        command_2 = f"{eumdac} tailor resources {res} -v" + debug_var
        print("\ncommand_2:", command_2)
        run_command_2 = subprocess.check_output(command_2, shell=True, text=True)
        print("\nrun_command_2:", run_command_2)
        # [3: ] Ignores first info line to focus on the number of resources. Debug lines are ingored.
        output_yamls_len = len(run_command_2.strip().split('{id:')[1:]) 
        print(f"\nobserved_number_of_yamls:", output_yamls_len)
        
        assert output_ids_len == output_yamls_len
        assert output_ids_len > 3 # at least


def test_tailor_tc3_3_resources_show_specific_id():
    resources = ["chains", "filters", "rois", "quicklooks"]
    resources_id = ["natural_color_disc", "hrseviri_natural_color", "portugal", "hrseviri_png"] # matching
    for res, res_id in zip(resources, resources_id):
        command = f"{eumdac} tailor resources {res} --id {res_id}" + debug_var
        print("\ncommand:", command)
        run_command = subprocess.check_output(command, shell=True, text=True)
        print("\nrun_command:", run_command)

        run_command_cleaned = remove_whitespace(run_command)
        expected_words = ["{id:", res_id]
        print(f"\nexpected_words:", expected_words)
        
        for word in expected_words:
            assert word in run_command_cleaned


def test_tailor_tc3_4_resources_save():
    resources = ["chains", "filters", "rois", "quicklooks"]
    resources_yaml = ["{id: test_chains, product: GLBSST, format: geotiff}",
                      "{id: test_filters, bands: [oa08_radiance], product: OLL1ERR}", 
                      "{id: test_rois, NSWE: [67, 35, -23, 16]}",
                      "{id: test_quicklooks, resample_method: cubic, stretch_method: min_max, product: MSGCLMK, format: jpeg_rgb}"]
    for res, res_yaml in zip(resources, resources_yaml):
        command = f"{eumdac} tailor resources {res} --save '{res_yaml}'" + debug_var
        print("\ncommand:", command)
        run_command = subprocess.check_output(command, shell=True, text=True)
        print("\nrun_command:", run_command)

        run_command_cleaned = remove_whitespace(run_command)
        expected_words = ["Saving", "successfully", "saved"]
        print(f"\nexpected_words:", expected_words)
        
        for word in expected_words:
            assert word in run_command_cleaned


def test_tailor_tc3_5_resources_update():
    resources = ["chains", "filters", "rois", "quicklooks"]
    resources_yaml = ["{id: test_chains, product: GLBSST, format: netcdf4}",
                      "{id: test_filters, bands: [oa07_radiance], product: OLL1ERR}", 
                      "{id: test_rois, NSWE: [65, 30, -25, 15]}",
                      "{id: test_quicklooks, resample_method: bilinear, stretch_method: min_max, product: MSGCLMK, format: jpeg_rgb}"]
    for res, res_yaml in zip(resources, resources_yaml):
        command = f"{eumdac} tailor resources {res} --update '{res_yaml}'" + debug_var
        print("\ncommand:", command)
        run_command = subprocess.check_output(command, shell=True, text=True)
        print("\nrun_command:", run_command)

        run_command_cleaned = remove_whitespace(run_command)
        expected_words = ["Updating", "successfully", "updated"]
        print(f"\nexpected_words:", expected_words)
        
        for word in expected_words:
            assert word in run_command_cleaned


def test_tailor_tc3_6_resources_delete():
    resources = ["chains", "filters", "rois", "quicklooks"]
    resources_id = ["test_chains", "test_filters", "test_rois", "test_quicklooks"]
    for res, res_id in zip(resources, resources_id):
        command = f"{eumdac} tailor resources {res} --delete '{res_id}'" + debug_var
        print("\ncommand:", command)
        run_command = subprocess.check_output(command, shell=True, text=True)
        print("\nrun_command:", run_command)

        run_command_cleaned = remove_whitespace(run_command)
        expected_words = ["Deleting", "successfully", "deleted"]
        print(f"\nexpected_words:", expected_words)
        
        for word in expected_words:
            assert word in run_command_cleaned



# ERR - Error message tests
# ERR.TC.1 – Correctness of error messages

def test_err_tc1_23_error_message_resources():
    command = f"{eumdac} tailor resources" + debug_var
    print("\ncommand:", command)
    run_command = subprocess.run(command, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    print("\nrun_command:", run_command)

    expected_err_words = ["following", "arguments", "required", "chains", "filters", "rois", "quicklooks"]
    print("\nexpected_err_words:", expected_err_words)

    for word in expected_err_words:
        assert word in remove_whitespace(run_command.stderr)


def test_err_tc1_24_error_message_misspelled_res():
    command = f"{eumdac} tailor ris" + debug_var
    print("\ncommand:", command)
    run_command = subprocess.run(command, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    print("\nrun_command:", run_command)

    expected_err_words = ["invalid", "choice", "choose", "resources", "res"]
    print("\nexpected_err_words:", expected_err_words)

    for word in expected_err_words:
        assert word in remove_whitespace(run_command.stderr)


def test_err_tc1_25_error_message_misspelled_chains():
    command = f"{eumdac} tailor res chin" + debug_var
    print("\ncommand:", command)
    run_command = subprocess.run(command, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    print("\nrun_command:", run_command)

    expected_err_words = ["invalid", "choice", "choose", "chains", "filters", "rois", "quicklooks"]
    print("\nexpected_err_words:", expected_err_words)

    for word in expected_err_words:
        assert word in remove_whitespace(run_command.stderr)


def test_err_tc1_26_error_message_valid_ids():
    resources = ["chains", "filters", "rois", "quicklooks"]
    for res in resources:
        command = f"{eumdac} tailor resources {res} --id no_id" + debug_var
        print("\ncommand:", command)
        run_command = subprocess.run(command, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        print("\nrun_command:", run_command)

        expected_err_words = ["Invalid", "ID", "Valid", "IDs", "are"]
        print("\nexpected_err_words:", expected_err_words)

    for word in expected_err_words:
        assert word in remove_whitespace(run_command.stderr)


def test_err_tc1_27_error_message_invalid_id_save():
    resources = ["chains", "filters", "rois", "quicklooks"]
    for res in resources:
        command = f"{eumdac} tailor resources {res} --save '{{id: fake}}'" + debug_var
        print("\ncommand:", command)
        run_command = subprocess.run(command, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        print("\nrun_command:", run_command)

        expected_err_words = ["invalid", "value", "for", "parameter", "missing", "configuration"]
        print("\nexpected_err_words:", expected_err_words)

    for word in expected_err_words:
        assert word in remove_whitespace(run_command.stderr)


def test_err_tc1_28_error_message_existing_save():
    resources = ["chains", "filters", "rois", "quicklooks"]
    resources_yaml = ["{id: natural_color_disc, product: HRSEVIRI, format: geotiff, name: Natural color disc, filter: hrseviri_natural_color}",
                      "{id: hrseviri_natural_color, bands: [channel_3, channel_2, channel_1], name: Natural color, product: HRSEVIRI}",
                      "{id: portugal, name: Portugal, NSWE: [42.280469, 36.838269, -9.526571, -6.389088]}",
                      "{id: msgclmk_jpeg_rgb, name: JPEG RGB size 100% - keep aspect ratio, resample_method: cubic, stretch_method: min_max, product: MSGCLMK, format: jpeg_rgb, filter: {bands: [cloud_mask]}}"]
    for res, res_yaml in zip(resources, resources_yaml):
        command = f"{eumdac} tailor resources {res} --save '{res_yaml}'" + debug_var
        print("\ncommand:", command)
        run_command = subprocess.run(command, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        print("\nrun_command:", run_command)

        expected_err_words = ["ID", "already", "exists", "--update", "save", "anyway"]
        print("\nexpected_err_words:", expected_err_words)

    for word in expected_err_words:
        assert word in remove_whitespace(run_command.stderr)


def test_err_tc1_29_error_message_non_existing_update():
    resources = ["chains", "filters", "rois", "quicklooks"]
    resources_yaml = ["{id: test_chains_non, product: HRSEVIRI, format: geotiff, name: Natural color disc, filter: hrseviri_natural_color}",
                      "{id: test_filters_non, bands: [channel_3, channel_2, channel_1], name: Natural color, product: HRSEVIRI}",
                      "{id: test_rois_non, name: Portugal, NSWE: [42.280469, 36.838269, -9.526571, -6.389088]}",
                      "{id: test_quicklooks_non, name: JPEG RGB size 100% - keep aspect ratio, resample_method: cubic, stretch_method: min_max, product: MSGCLMK, format: jpeg_rgb, filter: {bands: [cloud_mask]}}"]
    for res, res_yaml in zip(resources, resources_yaml):
        command = f"{eumdac} tailor resources {res} --update '{res_yaml}'" + debug_var
        print("\ncommand:", command)
        run_command = subprocess.run(command, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        print("\nrun_command:", run_command)

        expected_err_words = ["not", "found", "accessible", "404"]
        print("\nexpected_err_words:", expected_err_words)

    for word in expected_err_words:
        assert word in remove_whitespace(run_command.stderr)


def test_err_tc1_30_error_message_non_existing_delete():
    resources = ["chains", "filters", "rois", "quicklooks"]
    resources_ids = ["test_chains_non", "test_filters_non", "test_rois_non", "test_quicklooks_non"]
    for res, res_id in zip(resources, resources_ids):
        command = f"{eumdac} tailor resources {res} --delete {res_id}" + debug_var
        print("\ncommand:", command)
        run_command = subprocess.run(command, shell=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        print("\nrun_command:", run_command)

        expected_err_words = ["Invalid", "ID", "Valid", "are"]
        print("\nexpected_err_words:", expected_err_words)

    for word in expected_err_words:
        assert word in remove_whitespace(run_command.stderr)










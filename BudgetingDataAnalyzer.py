import csv
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt


def analyze_data():
    all_data = get_data()
    all_data_df = clean_data(all_data)

    calculate_gift_history(all_data_df)

    # previous_months_to_analyze = 12 * 2
    # graph_data(all_data_df, previous_months_to_analyze)


def get_data():
    with open("data/BudgetingData.csv", "r") as file:
        reader = csv.reader(file)
        data = list(reader)

    return data


def clean_data(data):
    # convert to a numpy array
    data = np.array(data)

    # find and remove empty rows
    empty_rows = np.where(data[:, 0] == "")[0]
    if empty_rows.size > 0:
        data = data[:empty_rows[0]]

    dates, headers = get_dates_and_headers(data)

    # remove dates and headers
    data = np.delete(data, 0, axis=0)
    data = np.delete(data, 0, axis=1)

    # Convert the array to a Pandas dataframe
    df = pd.DataFrame(data)

    # Convert strings to numbers
    df = df.apply(pd.to_numeric, errors='ignore')

    # Set the column headers and index to the dataframe
    df.columns = headers
    df.index = pd.to_datetime(dates)

    return df


def get_dates_and_headers(data):
    # get dates
    dates = data[1:, 0]
    dates = pd.to_datetime(dates).values.astype('datetime64[D]')
    print("Dates: " + str(dates))
    print()

    # get number of months and years
    months = len(dates)
    years = months / 12
    print("Total number of months: " + str(months))
    print("Total number of years: " + str(years))
    print()

    # get headers
    headers = data[0, 1:]
    print("Headers: " + str(headers))
    print()

    return dates, headers


def graph_data(data, previous_months_to_analyze):
    """
    Graphs the data in various ways

    :param data: the data to graph
    :param previous_months_to_analyze: the number of previous months to analyze
    """
    graph_budgeting_data(data, previous_months_to_analyze)
    graph_salary_data(data)
    graph_monthly_income_data(data)


def plot_and_save(column_1, column_2, data, file_name, previous_months_to_analyze, title, x_label, y_label):
    # Select columns between two headers during time period
    df = data.loc[:, column_1:column_2]
    if previous_months_to_analyze > 0:
        df = df.tail(previous_months_to_analyze)

    # Create a line plot of the data
    plt.close('all')
    plt.title(title)
    plt.xlabel(x_label)
    plt.ylabel(y_label)
    plt.grid()
    plt.plot(df)
    plt.legend(df.columns, loc="best")
    plt.xticks(rotation=45)

    # save the graph
    plt.savefig("graphs/" + file_name)


def graph_budgeting_data(data, previous_months_to_analyze):
    # from column
    column_1 = 'budgeting_gas'
    # to column
    column_2 = 'budgeting_kids'
    title = 'Budgeting Data'
    x_label = 'Month'
    y_label = 'Spent'
    file_name = 'BudgetingData.png'

    plot_and_save(column_1, column_2, data, file_name, previous_months_to_analyze,
                  title, x_label, y_label)


def graph_salary_data(data):
    # from column
    column_1 = 'annual_gross_pay_g'
    # to column
    column_2 = 'annual_gross_pay_j'
    title = 'Salary Data'
    x_label = 'Time'
    y_label = 'Annual Salary'
    file_name = 'SalaryData.png'

    plot_and_save(column_1, column_2, data, file_name, 0,
                  title, x_label, y_label)


def graph_monthly_income_data(data):
    # from column
    column_1 = 'income_total'
    # to column
    column_2 = 'income_total'
    title = 'Monthly Income Data'
    x_label = 'Time'
    y_label = 'Earnings'
    file_name = 'MonthlyIncomeData.png'

    plot_and_save(column_1, column_2, data, file_name, 0,
                  title, x_label, y_label)


def calculate_gift_history(data):
    data = add_income_and_gift_colums(data)
    years_to_calculate = [2019, 2020, 2021, 2022, 2023, 2024]
    find_gift_history_per_year(data, years_to_calculate)


def add_income_and_gift_colums(data):
    data['post_tax_income'] = data['income_total'] + data['additional_paycheck_deductions']
    data['total_gifts'] = data['budgeting_gifts'] + data['budgeting_xmas']
    return data


def find_gift_history_per_year(data, years_to_calculate):
    for year in years_to_calculate:
        year_str = str(year)
        year_data = data.copy()
        first_date = year_str + '-01-01'
        year_data = drop_index_before_date(year_data, first_date)
        last_date = year_str + '-12-31'
        year_data = drop_index_after_date(year_data, last_date)
        income_total = year_data['post_tax_income'].sum()
        gift_total = year_data['total_gifts'].sum()
        xmas_total = year_data['budgeting_xmas'].sum()
        gift_perc = round(gift_total/income_total, 4)*100
        gift_perc_str = str(gift_perc) + '%'
        print()
        print("Gift History in ", year_str)
        print("Total post-tax income: ", income_total)
        print("Total Christmas gifts spent: ", xmas_total)
        print("Total gifts spent: ", gift_total)
        print("Percentage of income: ", gift_perc_str)
        print()


def drop_index_before_date(data, date):
    """
    Drop rows with index before a given date.
    """
    return data[data.index >= date]


def drop_index_after_date(data, date):
    """
    Drop rows with index after a given date.
    """
    return data[data.index <= date]


if __name__ == "__main__":
    analyze_data()
